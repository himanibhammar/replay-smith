"""Freeze manifest for the paid ablation (Prompt 27D): hashes of every input that must not change between runs.

Evaluator-side. Writes hashes only (never held-out content). Any difference between a stored freeze and a recomputed one
means a change after the freeze: a new dated version must be made and earlier runs must not be pooled with later ones.
"""
from __future__ import annotations

import hashlib
import json
import random
import subprocess
from pathlib import Path
from typing import Optional

from replaysmith.engine.repair.aider.adapter import AiderAdapter, AiderRunConfig
from replaysmith.engine.validation.bugs import BUGS, heldout_file
from replaysmith.engine.validation.ground_truth import repo_root_from
from replaysmith.engine.validation.patch_inspector import PatchPolicy

FREEZE_VERSION = "2026-12-05"
ARMS = ("C0", "C1", "C2")
RUN_ORDER_SEED = 270512
EDIT_FORMAT = "diff"
MAX_REQUESTS_PER_ATTEMPT = 1          # one LLM request per attempt (no reflection); a researcher choice, frozen here
MAP_TOKENS = 0
ENGINE_FILES = ("validation/engine.py", "validation/patch_inspector.py", "validation/secret_scan.py", "validation/runners.py",
                "validation/replay_check.py", "validation/workspace.py", "validation/bugs.py")


def sha256_text_file(p: Path) -> str:
    """Line-ending-normalised (CRLF->LF) so the hash does not depend on checkout settings."""
    return hashlib.sha256(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def aider_flags(aider_python: Path) -> list[str]:
    """The static command line the adapter builds (placeholders for per-run paths)."""
    cfg = AiderRunConfig(aider_python=aider_python, edit_format=EDIT_FORMAT, max_requests=MAX_REQUESTS_PER_ATTEMPT, map_tokens=MAP_TOKENS)
    ad = AiderAdapter(cfg, proxy_url="http://127.0.0.1:PORT", proxy_token="TOKEN")
    cmd = ad._aider_cmd(Path("REPO"), Path("RUN_DIR"), Path("MSG_FILE"), ["EDITABLE_FILE"])
    return [str(x) for x in cmd[3:]]       # drop "<python> -m aider"


def aider_version(aider_python: Path) -> str:
    p = subprocess.run([str(aider_python), "-m", "aider", "--version"], capture_output=True, text=True, timeout=60)
    return (p.stdout or p.stderr).strip().split()[-1]


def run_order(bugs: list[str], arms: tuple[str, ...], k: int, seed: int = RUN_ORDER_SEED) -> list[tuple[str, str, int]]:
    """Deterministic shuffled list of (bug, arm, attempt). Same inputs -> same order."""
    cells = [(b, a, i) for b in sorted(bugs) for a in arms for i in range(1, k + 1)]
    random.Random(seed).shuffle(cells)
    return cells


def planned_runs(n_bugs: int, n_arms: int, k: int) -> int:
    return n_bugs * n_arms * k


def compute_freeze(root: Optional[Path] = None, spec_dir: Optional[Path] = None, aider_python: Optional[Path] = None) -> dict:
    root = root or repo_root_from()
    spec_dir = spec_dir or root / "storage/benchmarks/ablation_specs_27d"
    aider_python = aider_python or root / "storage/tools/aider-venv/Scripts/python.exe"
    pol = PatchPolicy()
    eng_dir = root / "apps/backend/src/replaysmith/engine"
    return {
        "freeze_version": FREEZE_VERSION,
        "spec_packages": {k: v["hash"] for k, v in json.loads((spec_dir / "manifest.json").read_text(encoding="utf-8")).items()},
        "spec_manifest_sha256": sha256_text_file(spec_dir / "manifest.json"),
        "heldout_suites_sha256": {b: sha256_text_file(heldout_file(b, root)) for b in BUGS},
        "validation_engine": {
            "replay_runs_default": 1,
            "patch_policy": {"allowed_source_globs": list(pol.allowed_source_globs), "max_changed_lines": pol.max_changed_lines,
                             "max_files": pol.max_files, "trivial_numbers": sorted(pol.trivial_numbers)},
            "source_sha256": {f: sha256_text_file(eng_dir / f) for f in ENGINE_FILES}},
        "aider": {"version": aider_version(aider_python), "edit_format": EDIT_FORMAT, "map_tokens": MAP_TOKENS,
                  "max_requests_per_attempt": MAX_REQUESTS_PER_ATTEMPT, "flags": aider_flags(aider_python),
                  "adapter_source_sha256": sha256_text_file(eng_dir / "repair/aider/adapter.py")},
        "spec_builder_sha256": sha256_text_file(eng_dir / "repair/spec_builder.py"),
        "run_order": {"seed": RUN_ORDER_SEED, "function": "random.Random(seed).shuffle over sorted(bug) x arm x attempt",
                      "arms": list(ARMS), "bugs": sorted(BUGS)},
    }


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        out.update(_flatten(v, key + ".") if isinstance(v, dict) else {key: json.dumps(v, sort_keys=True)})
    return out


def verify_freeze(stored: dict, root: Optional[Path] = None, **kw) -> list[str]:
    """Keys whose recomputed value differs from the stored freeze. Empty list = nothing changed since the freeze."""
    now = _flatten(compute_freeze(root, **kw))
    old = _flatten(stored)
    return sorted(k for k in set(now) | set(old) if now.get(k) != old.get(k))


# ---------------------------------------------------------------------------------------------------------------- v3 (2026-12-18)
FREEZE_V3_VERSION = "2026-12-18-v3"
EXPERIMENT_CODE_FILES = ("experiment/policy.py", "experiment/config.py", "experiment/spec_store.py", "experiment/feedback.py",
                         "experiment/categorize.py", "experiment/checks.py", "experiment/orchestrator.py", "experiment/runner.py",
                         "experiment/reporter.py")


def compute_freeze_v3(root: Optional[Path] = None, seal_code: bool = True, **kw) -> dict:
    """v2 content plus the iteration policy (max 3 iterations, 1 request each), validation mode, policy hash and, once sealed, the
    hashes of the orchestrator/runner/reporter sources. Supersedes the 2026-12-05 freeze (its 1-request-per-attempt choice)."""
    from replaysmith.engine.experiment.policy_history import POLICY_V3 as POLICY, policy_v3_sha256 as policy_sha256   # historical, never edited
    root = root or repo_root_from()
    f = compute_freeze(root, **kw)
    f["freeze_version"], f["supersedes"] = FREEZE_V3_VERSION, "2026-12-05"
    f["aider"]["max_iterations"] = POLICY["max_iterations"]
    f["aider"]["max_requests_per_iteration"] = POLICY["max_requests_per_iteration"]
    f["aider"]["max_requests_per_attempt"] = POLICY["max_iterations"] * POLICY["max_requests_per_iteration"]
    f["aider"]["iteration_timeout_s"] = POLICY["iteration_timeout_s"]
    f["validation_mode"] = POLICY["validation_mode"]
    f["attempt_wall_clock_limit_s"] = POLICY["attempt_wall_clock_limit_s"]
    f["policy"] = {"version": POLICY["version"], "sha256": policy_sha256()}
    eng = root / "apps/backend/src/replaysmith/engine"
    f["experiment_code_sha256"] = {n: sha256_text_file(eng / n) for n in EXPERIMENT_CODE_FILES} if seal_code else {}
    f["experiment_code_sealed"] = bool(seal_code)
    return f


def verify_freeze_v3(stored: dict, root: Optional[Path] = None, **kw) -> list[str]:
    now = _flatten(compute_freeze_v3(root, seal_code=bool(stored.get("experiment_code_sealed")), **kw))
    old = _flatten(stored)
    return sorted(k for k in set(now) | set(old) if now.get(k) != old.get(k))


# ---------------------------------------------------------------------------------------------------------------- v4 (2026-12-18)
FREEZE_V4_VERSION = "2026-12-18-v4"
EXPERIMENT_CODE_FILES_V4 = EXPERIMENT_CODE_FILES + ("experiment/policy_history.py",)


def compute_freeze_v4(root: Optional[Path] = None, seal_code: bool = True, **kw) -> dict:
    """v2 content (spec packages, held-out suites, engine, adapter, spec builder, run order) + the v4 policy with its TWO studies.
    Supersedes v3 (3 iterations for every arm), which was superseded before any model request. v2 and v3 freeze files stay as history."""
    from replaysmith.engine.experiment.policy import POLICY, policy_sha256
    root = root or repo_root_from()
    f = compute_freeze(root, **kw)
    f["freeze_version"], f["supersedes"] = FREEZE_V4_VERSION, "2026-12-18-v3"
    f["aider"].pop("max_requests_per_attempt", None)                  # per study now
    f["aider"]["max_requests_per_iteration"] = POLICY["max_requests_per_iteration"]
    f["aider"]["iteration_timeout_s"] = POLICY["iteration_timeout_s"]
    f["studies"] = POLICY["studies"]
    f["validation_mode"] = POLICY["validation_mode"]
    f["attempt_wall_clock_limit_s"] = POLICY["attempt_wall_clock_limit_s"]
    f["policy"] = {"version": POLICY["version"], "sha256": policy_sha256()}
    eng = root / "apps/backend/src/replaysmith/engine"
    f["experiment_code_sha256"] = {n: sha256_text_file(eng / n) for n in EXPERIMENT_CODE_FILES_V4} if seal_code else {}
    f["experiment_code_sealed"] = bool(seal_code)
    return f


def verify_freeze_v4(stored: dict, root: Optional[Path] = None, **kw) -> list[str]:
    now = _flatten(compute_freeze_v4(root, seal_code=bool(stored.get("experiment_code_sealed")), **kw))
    old = _flatten(stored)
    return sorted(k for k in set(now) | set(old) if now.get(k) != old.get(k))

