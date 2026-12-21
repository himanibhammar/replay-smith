"""v5 freeze computation, verification and the frozen-configuration view the orchestrator reads (NEW module; CODE ONLY here: no freeze file is written
by importing or testing this module; ``scripts/freeze_v5.py --write`` writes one only after the owner types the confirmation text).

Two phases, two freeze files (never edited afterwards; a change creates a new dated version and invalidates earlier runs for pooling):
* ``v5a`` (pilot): code, policy, bug registry, injection patches, visible and held-out suites, C0 packages for every candidate, Aider version and flags,
  edit format, model id, price and FX entries (source URL and verification date), the pilot plan lock and seed, reporter version and analysis rules.
* ``v5b`` (main): everything in v5a plus the selected bugs (from the committed selection record), the C0/C0R/C1 packages of the selected bugs, K, the main
  plan lock and seed, and the hash of the v5a file it follows.

The dict has the same keys ``FrozenConfig`` reads (studies, aider, run_order, policy, spec_packages, ...), so the unchanged orchestrator runs on it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Optional

from replaysmith.engine.experiment.config import FrozenConfig
from replaysmith.engine.experiment.pilot_v5 import pilot_plan
from replaysmith.engine.experiment.policy import POLICY
from replaysmith.engine.experiment.policy_v5 import ARMS, POLICY_V5, PILOT_K, STUDIES_V5, canonical, policy_v5_sha256
from replaysmith.engine.experiment.spec_store import spec_hash
from replaysmith.engine.repair.ablation_freeze import (EDIT_FORMAT, ENGINE_FILES, MAP_TOKENS, _flatten, aider_flags, run_order, sha256_text_file)
from replaysmith.engine.validation.ground_truth import repo_root_from

PILOT_SEED = 390101          # fixed here, before any run; arbitrary
MAIN_SEED = 390102
ATTEMPT_LIMIT_S = 900
ITERATION_TIMEOUT_S = 240
SPEC_SOURCE_REL = "storage/research/v5/pipeline/specs"
SELECTION_RECORD_REL = "docs/research/v5_selection_record.json"
# every source file whose change after the freeze must be visible (relative to the engine package)
CODE_FILES = ("experiment/policy_v5.py", "experiment/pilot_v5.py", "experiment/reporter_v5.py", "experiment/plan_v5.py", "experiment/runner_v5.py",
              "experiment/freeze_v5.py", "experiment/v5_hooks.py", "experiment/orchestrator.py", "experiment/policy.py", "experiment/config.py",
              "experiment/spec_store.py", "experiment/categorize.py", "experiment/checks.py", "experiment/feedback.py", "experiment/runner.py", "experiment/reporter.py",
              "validation/v5_registry.py", "validation/v5_workspace.py", "validation/v5_leakscan.py", "validation/v5_engine.py",
              "repair/spec_builder_v5.py", "repair/aider/adapter.py",
              "budget/proxy.py", "budget/manager.py", "budget/config.py", "budget/upstreams.py", "budget/usage_log.py", "budget/redaction.py", "budget/tokens.py") + tuple(ENGINE_FILES)


def load_spec_texts(root: Path, bug: str, arms) -> dict:
    return {a: (root / SPEC_SOURCE_REL / bug / f"{a}.txt").read_text(encoding="utf-8") for a in arms if (root / SPEC_SOURCE_REL / bug / f"{a}.txt").exists()}


def spec_packages(root: Path, bugs, arms) -> dict:
    """Same formula as the spec store, so a frozen hash equals what the orchestrator verifies before any request."""
    from replaysmith.engine.validation.v5_registry import EDITABLE_FILES
    out = {}
    for b in bugs:
        for a, text in load_spec_texts(root, b, arms).items():
            out[f"{b}/{a}"] = spec_hash(a, text, list(EDITABLE_FILES[b]))
    return out


def write_spec_store(root: Path, out_dir: Path, bugs, arms) -> Path:
    """Materialise the JSON spec files the orchestrator loads (``<bug>/<arm>.json``) from the committed ``.txt`` packages. Evaluator-side, git-ignored location."""
    from replaysmith.engine.validation.v5_registry import EDITABLE_FILES
    for b in bugs:
        for a, text in load_spec_texts(root, b, arms).items():
            d = Path(out_dir) / b
            d.mkdir(parents=True, exist_ok=True)
            files = sorted(EDITABLE_FILES[b])
            (d / f"{a}.json").write_text(json.dumps({"task_message": text, "editable_files": files, "content_hash": spec_hash(a, text, files)}), encoding="utf-8")
    return Path(out_dir)


def evidence_flags_v5(root: Path) -> dict:
    """{"HB-001/C1": evidence_contains_defect, ...} from the evaluator-side pipeline output; recorded in every attempt record, never shown to the agent."""
    out = {}
    for f in sorted((root / "storage/research/v5/pipeline").glob("HB-*_specs.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for arm, v in d["specs"].items():
            out[f"{d['bug']}/{arm}"] = bool(v.get("evidence_contains_defect"))
    return out


def plan_runs(phase: str, bugs, arms, k: int, seed: int) -> list:
    if phase == "pilot":
        return [{"run_id": f"{b}-{a}-a{i}", "bug": b, "arm": a, "attempt": i} for b, a, i in pilot_plan(bugs, k, seed)]
    return [{"run_id": f"{b}-{a}-a{i}", "bug": b, "arm": a, "attempt": i} for b, a, i in run_order(list(bugs), tuple(arms), k, seed)]


def plan_sha256(phase: str, bugs, arms, k: int, seed: int, study: str) -> str:
    runs = plan_runs(phase, bugs, arms, k, seed)
    return hashlib.sha256(canonical({"phase": phase, "study": study, "bugs": sorted(bugs), "arms": list(arms), "k": k, "seed": seed, "runs": runs}).encode()).hexdigest()


def compute_freeze_v5(phase: str, root: Optional[Path] = None, version: str = "", model_id: str = "gemini-3.8-flash", billing_mode: str = "paid", k_main: Optional[int] = None,
                      selection_path: Optional[Path] = None, pilot_freeze_path: Optional[Path] = None, aider_python: Optional[Path] = None, allow_any_k: bool = False) -> dict:
    """The hashes a v5 phase depends on. ``phase`` is ``pilot`` (v5a) or ``main`` (v5b). Hashes only; never held-out text."""
    from replaysmith.engine.budget.config import gemini_budget_config
    from replaysmith.engine.repair.ablation_freeze import aider_version
    from replaysmith.engine.repair.ablation_freeze_v5 import compute_freeze_v5a
    from replaysmith.engine.validation.patch_inspector import PatchPolicy
    from replaysmith.engine.validation.v5_registry import V5_BUGS
    assert phase in ("pilot", "main")
    root = root or repo_root_from()
    eng = root / "apps/backend/src/replaysmith/engine"
    aider_python = aider_python or root / "storage/tools/aider-venv/Scripts/python.exe"
    cfg = gemini_budget_config()
    price, fx = cfg.price_for(model_id), cfg.fx
    pol = PatchPolicy()
    if phase == "pilot":
        bugs, arms, k, seed, study = sorted(V5_BUGS), ["C0"], PILOT_K, PILOT_SEED, "v5_pilot"
    else:
        sel = json.loads(Path(selection_path).read_text(encoding="utf-8")) if selection_path else {}
        if not sel.get("study_runs") or not sel.get("selected"):
            raise ValueError("no discriminating bug found: the selection record does not allow the main study")
        bugs, arms, k, seed, study = sorted(sel["selected"]), list(ARMS), int(k_main or 0), MAIN_SEED, "v5_main"
        if k not in (4, 5, 6, 7) and not (allow_any_k and k >= 1):
            raise ValueError("k_main must be given for the main phase (the pre-registered preference is 5, else 4)")
    studies = {"v5_pilot": {**STUDIES_V5["v5_pilot"], "k": PILOT_K}}
    if phase == "main":
        studies["v5_main"] = {**STUDIES_V5["v5_main"], "k": k}
    base = compute_freeze_v5a(root, None)
    out = {
        "freeze_version": version or f"v5{'a' if phase == 'pilot' else 'b'}",
        "phase": phase, "study": study, "studies": studies,
        "code_sha256": {n: sha256_text_file(eng / n) for n in CODE_FILES},
        "policy": {"version": POLICY_V5["version"], "sha256": policy_v5_sha256()},
        "proxy_policy": dict(POLICY["proxy"]),
        "reference_app_tree_sha256": base["reference_app_tree_sha256"], "bugs": base["bugs"], "editable_files_sha256": base["editable_files_sha256"],
        "spec_packages": spec_packages(root, bugs, arms),
        "aider": {"version": aider_version(aider_python), "edit_format": EDIT_FORMAT, "map_tokens": MAP_TOKENS, "max_requests_per_iteration": 1, "iteration_timeout_s": ITERATION_TIMEOUT_S,
                  "flags": aider_flags(aider_python)},
        "validation_mode": "docker", "attempt_wall_clock_limit_s": ATTEMPT_LIMIT_S,
        "validation_engine": {"patch_policy": {"allowed_source_globs": list(pol.allowed_source_globs), "max_changed_lines": pol.max_changed_lines, "max_files": pol.max_files,
                                               "trivial_numbers": sorted(pol.trivial_numbers)}},
        "model": {"id": model_id, "billing_mode": billing_mode},
        "price_entry": ({"input_usd_per_mtok": price.input_usd_per_mtok, "output_usd_per_mtok": price.output_usd_per_mtok, "thinking_usd_per_mtok": price.thinking_usd_per_mtok,
                         "price_source_url": price.price_source_url, "verified_on": price.verified_on, "valid_until": price.valid_until, "status": price.status} if price else None),
        "fx_entry": {"usd_to_inr": fx.usd_to_inr, "source_url": fx.source_url, "verified_on": fx.verified_on, "status": fx.status},
        "run_order": {"seed": seed, "function": "random.Random(seed).shuffle over sorted(bug) x arm x attempt", "arms": list(arms), "bugs": list(bugs)},
        "plan_lock_sha256": plan_sha256(phase, bugs, arms, k, seed, study),
        "analysis_rules_sha256": sha256_text_file(root / "docs/research/PREREG_v5.md"),
        "cost_model": {"multiplier": 1.5, "calibration_assumption": 0.7361, "measurement_sha256": sha256_text_file(root / "storage/research/v5/request_size_measurement.json")},
    }
    if phase == "main":
        out["selection_record_sha256"] = sha256_text_file(Path(selection_path))
        out["k"] = k
        if pilot_freeze_path:
            out["pilot_freeze_sha256"] = sha256_text_file(Path(pilot_freeze_path))
    return out


def verify_freeze_v5(stored: dict, root: Optional[Path] = None, selection_path: Optional[Path] = None, pilot_freeze_path: Optional[Path] = None, allow_any_k: bool = False) -> list:
    """Dotted keys whose recomputed value differs from the stored freeze (empty = nothing changed)."""
    phase = stored["phase"]
    now = compute_freeze_v5(phase, root, version=stored.get("freeze_version", ""), model_id=stored["model"]["id"], billing_mode=stored["model"]["billing_mode"],
                            k_main=stored.get("k"), selection_path=selection_path, pilot_freeze_path=pilot_freeze_path, allow_any_k=allow_any_k)
    a, b = _flatten(now), _flatten(stored)
    return sorted(x for x in set(a) | set(b) if a.get(x) != b.get(x))


def verify_freeze_v5a(stored: dict, root: Optional[Path] = None) -> list:
    if stored.get("phase") != "pilot":
        return ["phase"]
    return verify_freeze_v5(stored, root)


def verify_freeze_v5b(stored: dict, root: Optional[Path] = None, selection_path: Optional[Path] = None, pilot_freeze_path: Optional[Path] = None, allow_any_k: bool = False) -> list:
    if stored.get("phase") != "main":
        return ["phase"]
    return verify_freeze_v5(stored, root, selection_path, pilot_freeze_path, allow_any_k)


class FrozenConfigV5(FrozenConfig):
    """The frozen configuration view for v5: identical to ``FrozenConfig`` except that the policy check uses the v5 policy object."""

    @classmethod
    def load_v5(cls, path: Path, study: str) -> "FrozenConfigV5":
        fc = cls(json.loads(Path(path).read_text(encoding="utf-8")), Path(path), study)
        fc.study_cfg
        return fc

    def policy_matches_code(self) -> bool:
        want = {k: v for k, v in POLICY_V5["studies"][self.study].items() if k != "k"}
        have = {k: v for k, v in self.study_cfg.items() if k != "k"}
        return policy_v5_sha256() == self.policy_sha256 and want == have


def default_freeze_path(root: Path, phase: str, today: str) -> Path:
    return root / "docs" / "research" / f"ablation_freeze_{today}_v5{'a' if phase == 'pilot' else 'b'}.json"
