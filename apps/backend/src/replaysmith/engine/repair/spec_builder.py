"""RepairSpecificationBuilder: renders the task an agent receives under two ablation conditions.

C0 = plain bug ticket (what a reporter would file: title, symptom, steps, observed request/response).
C1 = C0 + ReplaySmith evidence package (minimal repro, fingerprint, regression-test assertions, localization, step roles).
Both get the SAME editable-file pool, so the only difference between conditions is information, not search space.

Token counts use ``budget.tokens.estimate_tokens`` (bytes/3, deliberately over-estimates). Budgets: C1 <= 2500, C0 <= 800.
Every spec is redacted, leak-scanned (raises ``SpecLeakError``) and carries a stable content hash.
Nothing here reads evaluator-only ground truth except the leak scanner, which only compares against it.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from replaysmith.engine.budget.redaction import scrub_text
from replaysmith.engine.budget.tokens import estimate_tokens
from replaysmith.engine.repair.context_builder import redact_sensitive_dict
from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.ground_truth import EVALUATOR_BANNER, ground_truth_dir, repo_root_from

BUDGET = {"C0": 800, "C1": 2500, "C2": 2500}
FORBIDDEN_MARKERS = (EVALUATOR_BANNER, "research_ground_truth", "BUG_CATALOG", "heldout", "held-out", "held_out", "ground_truth",
                     "Controlled Benchmark Defect", "BUGGY VARIANT", "FIXED / CLEAN VARIANT", "bug_mode", "BUG_MODE", "fix.patch")
_ID = re.compile(r"\bBUG-\d{3}\b|\bBUG_\d{3}\b")


class SpecBudgetError(ValueError):
    pass


class SpecLeakError(ValueError):
    def __init__(self, leaks: list[str]):
        super().__init__("specification leaks evaluator-only material: " + "; ".join(leaks[:5]))
        self.leaks = leaks


@dataclass
class EvidenceBundle:
    title: str
    symptom: dict                                  # {method, path, status, message}
    trace: list[str]                               # every recorded step "METHOD path -> status"
    failing_request: Optional[dict] = None         # recorded JSON payload of the failing request (redacted at render)
    minimized: list[dict] = field(default_factory=list)   # {step, method, path, payload}
    roles: dict = field(default_factory=dict)      # {"i3": "SETUP", ...}
    fingerprint: str = ""
    test_assertions: list[str] = field(default_factory=list)
    localization: list[dict] = field(default_factory=list)  # {file, line, score, tie_group}
    localization_note: str = ""
    oracle_location: Optional[dict] = None         # C2 only, evaluator-supplied: {"file": ..., "function": ...} (location, never the fix)
    editable_pool: list[str] = field(default_factory=list)  # repo-relative source files (never tests)


@dataclass
class RepairSpec:
    condition: str
    task_message: str
    editable_files: list[str]
    estimated_tokens: int
    budget_tokens: int
    sections: list[str]
    dropped_sections: list[str]
    content_hash: str

    def as_dict(self) -> dict:
        return self.__dict__.copy()


# ------------------------------------------------------------------ leak scanner
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _ground_truth_lines(repo_root: Path, evidence_text: str) -> set[str]:
    """Normalised distinctive lines of ground truth, minus anything that is itself recorded production evidence."""
    out: set[str] = set()
    ev = _norm(evidence_text)
    gt = ground_truth_dir(repo_root)
    files = []
    if gt.is_dir():
        files += [p for p in gt.rglob("*") if p.is_file() and p.suffix in (".patch", ".py", ".md", ".json") and "pipeline_results" not in p.name
                  and "overfit_results" not in p.name and "engine_results" not in p.name]
    bench = repo_root / "demo-shop" / "benchmarks"
    if bench.is_dir():
        files += [p for p in bench.rglob("*") if p.is_file() and p.suffix in (".patch", ".md", ".json")]
    for p in files:
        try:
            text = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            if p.suffix == ".patch" and not (line.startswith(("+", "-")) and not line.startswith(("+++", "---"))):
                continue
            n = _norm(line.lstrip("+-"))
            if len(n) >= 40 and n not in ev:
                out.add(n)
    return out


def scan_leaks(text: str, repo_root: Optional[Path] = None, evidence_text: str = "") -> list[str]:
    """Return leak descriptions (empty = clean). Never echoes the leaked secret/ground-truth text beyond a short tag."""
    repo_root = repo_root or repo_root_from()
    leaks: list[str] = []
    low = text.lower()
    for m in FORBIDDEN_MARKERS:
        if m.lower() in low:
            leaks.append(f"forbidden marker {m!r}")
    if _ID.search(text):
        leaks.append("benchmark bug identifier present")
    for f in secret_scan.scan_lines(("spec", i, l) for i, l in enumerate(text.splitlines(), 1)):
        leaks.append(f"secret-like content ({f.rule}) at line {f.line}")
    n_text = _norm(text)
    hits = [g for g in _ground_truth_lines(repo_root, evidence_text) if g in n_text]
    if hits:
        leaks.append(f"{len(hits)} line(s) copied from ground-truth/benchmark files")
    return leaks


# ------------------------------------------------------------------ builder
def _red(obj: Any) -> str:
    return scrub_text(json.dumps(redact_sensitive_dict(obj), sort_keys=True, ensure_ascii=True))


class RepairSpecificationBuilder:
    def __init__(self, repo_root: Optional[Path] = None) -> None:
        self.repo_root = repo_root or repo_root_from()

    # sections -> text -------------------------------------------------------------------------
    @staticmethod
    def _ticket(b: EvidenceBundle) -> list[tuple[str, str]]:
        s = b.symptom
        return [
            ("ticket", f"BUG REPORT: {b.title}\n\nObserved: {s['method']} {s['path']} returned HTTP {s['status']}.\nServer message: {scrub_text(str(s.get('message', ''))[:300])}"),
            ("steps", "Steps that were recorded (in order):\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(b.trace))),
            ("failing_request", "Failing request body (credentials redacted): " + (_red(b.failing_request) if b.failing_request is not None else "none")),
        ]

    @staticmethod
    def _evidence(b: EvidenceBundle, max_assertions: int, oracle: bool = False) -> list[tuple[str, str]]:
        parts: list[tuple[str, str]] = []
        if b.minimized:
            parts.append(("minimal_repro", "Minimal reproduction (ReplayDD, 1-minimal; other steps are not needed to reproduce):\n" +
                          "\n".join(f"- step {m['step']}: {m['method']} {m['path']} {_red(m['payload'])}" for m in b.minimized)))
        if b.fingerprint:
            parts.append(("fingerprint", f"Failure fingerprint: {b.fingerprint[:16]} (structural hash of the failing status/path/message; the fix must remove it)."))
        if b.test_assertions:
            a = b.test_assertions[:max_assertions]
            parts.append(("test_assertions", "A regression test generated from this trace asserts (it must pass after the fix):\n" + "\n".join(f"- {scrub_text(x)}" for x in a)))
        if oracle:
            if not b.oracle_location:
                raise ValueError("C2 requires bundle.oracle_location")
            o = b.oracle_location
            parts.append(("localization", f"Defect location (supplied by the evaluator, NOT produced by ReplaySmith): file {o['file']}, function {o['function']}()."))
        elif b.localization:
            rows = "\n".join(f"- {l['file']}:{l['line']} score={l['score']} (tied with {l['tie_group']} location(s))" for l in b.localization[:3])
            parts.append(("localization", "Suspicious locations from spectrum-based localization (a ranking, NOT proof; ties mean the tool cannot tell them apart):\n" + rows +
                          (("\n" + b.localization_note) if b.localization_note else "")))
        if b.roles:
            parts.append(("step_roles", "Step roles (Necessity Map; UNCLEAR = no verdict): " + ", ".join(f"{k}={v}" for k, v in b.roles.items())))
        return parts

    @staticmethod
    def _instructions() -> str:
        return ("TASK: Fix the application source so the reported behaviour is correct. Make the smallest change that fixes the cause, "
                "only in the files you were given. Do not edit tests, configuration, or dependency files; do not run commands.")

    def build(self, bundle: EvidenceBundle, condition: str) -> RepairSpec:
        if condition not in BUDGET:
            raise ValueError("condition must be 'C0', 'C1' or 'C2'")
        budget = BUDGET[condition]
        base = self._ticket(bundle)
        dropped: list[str] = []
        oracle = condition == "C2"
        evidence = self._evidence(bundle, 8, oracle) if condition in ("C1", "C2") else []

        def render(secs: list[tuple[str, str]]) -> str:
            return "\n\n".join([t for _, t in secs] + [self._instructions()])

        secs = base + evidence
        # trim: shrink assertions, then drop lowest-priority evidence (roles, localization, test_assertions), never the ticket/steps
        order = ["step_roles", "localization", "test_assertions", "fingerprint", "minimal_repro"]
        if oracle:
            order.remove("localization")        # the oracle location is the point of C2: never trimmed, budget error instead
        if condition in ("C1", "C2"):
            for n in (8, 4, 2, 1, 0):
                if estimate_tokens(render(base + self._evidence(bundle, n, oracle))) <= budget:
                    secs = base + self._evidence(bundle, n, oracle)
                    break
            else:
                secs = base + self._evidence(bundle, 0, oracle)
        while estimate_tokens(render(secs)) > budget:
            drop = next((s for s in order if any(k == s for k, _ in secs)), None)
            if drop is None:
                # last resort: shorten the recorded step list to its last 12 entries
                if any(k == "steps" for k, _ in secs) and len(bundle.trace) > 12:
                    b2 = EvidenceBundle(**{**bundle.__dict__, "trace": bundle.trace[-12:]})
                    secs = [(k, v) for k, v in self._ticket(b2) if k == "steps"] + [x for x in secs if x[0] != "steps"]
                    dropped.append("steps(trimmed to last 12)")
                    if estimate_tokens(render(secs)) <= budget:
                        break
                raise SpecBudgetError(f"{condition}: mandatory content needs {estimate_tokens(render(secs))} estimated tokens > budget {budget}")
            secs = [x for x in secs if x[0] != drop]
            dropped.append(drop)
        text = render(secs)
        ev_text = " ".join([" ".join(bundle.trace), json.dumps(bundle.failing_request or {}), str(bundle.symptom.get("message", ""))])
        leaks = scan_leaks(text, self.repo_root, ev_text)
        if leaks:
            raise SpecLeakError(leaks)
        files = sorted(bundle.editable_pool)
        h = hashlib.sha256(json.dumps({"c": condition, "m": text, "f": files}, sort_keys=True).encode("utf-8")).hexdigest()
        return RepairSpec(condition, text, files, estimate_tokens(text), budget, [k for k, _ in secs] + ["instructions"], dropped, h)
