"""v5 task packages: C0, C0R and C1 (nested: C0 within C0R within C1). C2 stays in the v4 builder and is not part of the v5 plan.

C0   plain ticket: symptom-level title, the observed request with its status, the ordered recorded requests ("METHOD path -> status"),
     the files the agent may edit. No server message text, no bodies, no responses.
C0R  C0 plus RAW observations only: every recorded request body in original order (credentials redacted) and the redacted body of the
     failing response. No minimisation, no fingerprint, no necessity labels, no localisation, no synthesised assertions.
C1   C0R plus the ReplaySmith evidence produced by the unchanged pipeline from the same recording: 1-minimal reproduction, failure
     fingerprint, assertions of the synthesised regression test, spectrum localisation, step roles (ESSENTIAL/NOISE/UNCLEAR only; the
     retired TRIGGER label is never shown). Nothing here is tuned on the v5 bugs.
Every package is leak-scanned against the evaluator-only ground truth (v4 and v5 areas) and carries a stable content hash. The editable
file set is fixed per bug and identical across the three arms, so the arms differ in information only.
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
from replaysmith.engine.repair.spec_builder import (FORBIDDEN_MARKERS, RepairSpec, RepairSpecificationBuilder, SpecBudgetError, SpecLeakError,
                                                    EvidenceBundle, scan_leaks as scan_leaks_v4, _norm)
from replaysmith.engine.validation import secret_scan
from replaysmith.engine.validation.ground_truth import repo_root_from

BUDGET_V5 = {"C0": 900, "C0R": 2200, "C1": 3800}
ARMS_V5 = ("C0", "C0R", "C1")
_ID_V5 = re.compile(r"\b(?:BUG|HB|TB)[-_]\d{3}\b")
_RETIRED = {"TRIGGER": "UNCLEAR"}


@dataclass
class RawObservation:
    method: str
    path: str
    status: int
    request_body: Optional[Any] = None


@dataclass
class V5Evidence:
    title: str
    symptom: dict                                   # {method, path, status}
    trace: list                                     # "METHOD path -> status", in order
    raw: list = field(default_factory=list)         # RawObservation, in order
    failing_response: Optional[Any] = None          # recorded JSON body of the failing response
    bundle: Optional[EvidenceBundle] = None         # ReplaySmith processed evidence (C1 only)


def _red(obj: Any) -> str:
    return scrub_text(json.dumps(redact_sensitive_dict(obj), sort_keys=True, ensure_ascii=True))


def _v5_ground_truth_lines(repo_root: Path, evidence_text: str) -> set:
    out: set = set()
    ev = _norm(evidence_text)
    gt5 = repo_root / "storage" / "benchmarks" / "ground_truth_v5"
    files = [p for p in gt5.rglob("*") if p.is_file() and p.suffix in (".patch", ".py") and "pipeline" not in p.name] if gt5.is_dir() else []
    files += [p for p in (repo_root / "demo-shop-l" / "benchmarks").rglob("*.patch")] if (repo_root / "demo-shop-l" / "benchmarks").is_dir() else []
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


def scan_leaks_v5(text: str, repo_root: Optional[Path] = None, evidence_text: str = "") -> list:
    repo_root = repo_root or repo_root_from()
    leaks = scan_leaks_v4(text, repo_root, evidence_text)
    if _ID_V5.search(text) and "benchmark bug identifier present" not in leaks:
        leaks.append("benchmark bug identifier present")
    n_text = _norm(text)
    hits = [g for g in _v5_ground_truth_lines(repo_root, evidence_text) if g in n_text]
    if hits:
        leaks.append(f"{len(hits)} line(s) copied from v5 ground-truth files")
    return leaks


class V5SpecBuilder:
    def __init__(self, repo_root: Optional[Path] = None) -> None:
        self.repo_root = repo_root or repo_root_from()

    @staticmethod
    def _c0(e: V5Evidence) -> list:
        s = e.symptom
        return [("ticket", f"BUG REPORT: {e.title}\n\nObserved: {s['method']} {s['path']} returned HTTP {s['status']}."),
                ("steps", "Steps that were recorded (in order):\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(e.trace)))]

    @staticmethod
    def _raw(e: V5Evidence) -> list:
        rows = [f"{i}. {r.method} {r.path} {_red(r.request_body) if r.request_body is not None else '(no body)'} -> {r.status}" for i, r in enumerate(e.raw)]
        parts = [("raw_requests", "Recorded requests with their bodies (credentials redacted), unprocessed and in original order:\n" + "\n".join(rows))]
        if e.failing_response is not None:
            parts.append(("failing_response", "Body of the failing response (recorded, redacted): " + _red(e.failing_response)[:600]))
        return parts

    @staticmethod
    def _c1(e: V5Evidence, max_assertions: int) -> list:
        b = e.bundle
        if b is None:
            return []
        roles = {k: _RETIRED.get(v, v) for k, v in (b.roles or {}).items()}
        b2 = EvidenceBundle(**{**b.__dict__, "roles": roles})
        return RepairSpecificationBuilder._evidence(b2, max_assertions, False)

    @staticmethod
    def _instructions() -> str:
        return RepairSpecificationBuilder._instructions()

    def build(self, e: V5Evidence, condition: str, editable_files: list) -> RepairSpec:
        if condition not in BUDGET_V5:
            raise ValueError("condition must be one of C0, C0R, C1")
        budget = BUDGET_V5[condition]

        def render(secs: list) -> str:
            return "\n\n".join([t for _, t in secs] + [self._instructions()])

        base = self._c0(e)
        raw = self._raw(e) if condition in ("C0R", "C1") else []
        dropped: list = []
        secs = base + raw
        if condition == "C1":
            for n in (8, 4, 2, 1, 0):
                cand = base + raw + self._c1(e, n)
                if estimate_tokens(render(cand)) <= budget:
                    secs = cand
                    break
            else:
                secs = base + raw + self._c1(e, 0)
            order = ["step_roles", "localization", "test_assertions", "fingerprint", "minimal_repro"]
            while estimate_tokens(render(secs)) > budget:
                drop = next((s for s in order if any(k == s for k, _ in secs)), None)
                if drop is None:
                    break
                secs = [x for x in secs if x[0] != drop]
                dropped.append(drop)
        if estimate_tokens(render(secs)) > budget:
            raise SpecBudgetError(f"{condition}: needs {estimate_tokens(render(secs))} estimated tokens > budget {budget}")
        text = render(secs)
        ev_text = " ".join([" ".join(e.trace), json.dumps([r.request_body for r in e.raw], default=str), json.dumps(e.failing_response, default=str)])
        leaks = scan_leaks_v5(text, self.repo_root, ev_text)
        if leaks:
            raise SpecLeakError(leaks)
        files = sorted(editable_files)
        h = hashlib.sha256(json.dumps({"c": condition, "m": text, "f": files}, sort_keys=True).encode("utf-8")).hexdigest()
        return RepairSpec(condition, text, files, estimate_tokens(text), budget, [k for k, _ in secs] + ["instructions"], dropped, h)
