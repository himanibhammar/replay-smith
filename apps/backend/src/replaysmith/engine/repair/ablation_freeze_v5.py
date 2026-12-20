"""v5a / v5b freeze computation and verification (CODE ONLY: written and unit-tested, never executed as a freeze here).

``compute_freeze_v5a`` hashes everything a v5 pilot depends on: the v5 code, the policy object, the reference app tree, the registry,
injection patches, visible and held-out suites, and the C0 packages when a spec directory is given. ``verify_freeze_v5a`` recomputes
and returns the dotted keys that differ from a stored freeze file. No freeze file is created by this module.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Optional

from replaysmith.engine.repair.ablation_freeze import _flatten, sha256_text_file
from replaysmith.engine.validation.ground_truth import repo_root_from

V5_CODE_FILES = ("experiment/policy_v5.py", "experiment/pilot_v5.py", "experiment/reporter_v5.py", "experiment/v5_hooks.py", "experiment/orchestrator.py",
                 "validation/v5_registry.py", "validation/v5_workspace.py", "validation/v5_leakscan.py", "validation/v5_engine.py",
                 "repair/spec_builder_v5.py", "repair/ablation_freeze_v5.py")
FREEZE_V5A_VERSION = "v5a"


def _tree(root: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc" and ".pytest_cache" not in p.parts):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def compute_freeze_v5a(root: Optional[Path] = None, spec_dir: Optional[Path] = None, version: str = FREEZE_V5A_VERSION) -> dict:
    from replaysmith.engine.experiment.policy_v5 import POLICY_V5, policy_v5_sha256
    from replaysmith.engine.validation.v5_registry import V5_BUGS, EDITABLE_FILES, ground_truth_v5_dir
    root = root or repo_root_from()
    eng = root / "apps/backend/src/replaysmith/engine"
    gt = ground_truth_v5_dir(root)
    out = {"freeze_version": version, "code_sha256": {n: sha256_text_file(eng / n) for n in V5_CODE_FILES},
           "policy": {"version": POLICY_V5["version"], "sha256": policy_v5_sha256()},
           "reference_app_tree_sha256": _tree(root / "demo-shop-l" / "src") if (root / "demo-shop-l" / "src").is_dir() else None,
           "bugs": {}, "editable_files_sha256": {}}
    for b, spec in V5_BUGS.items():
        d = gt / b
        inj = root / spec.inject_patch
        out["bugs"][b] = {"inject_patch_sha256": sha256_text_file(inj) if inj.exists() else None,
                          "har_sha256": sha256_text_file(root / spec.har) if (root / spec.har).exists() else None,
                          "visible_sha256": {p.name: sha256_text_file(p) for p in sorted((d / "visible").glob("test_*.py"))} if d.is_dir() else {},
                          "heldout_sha256": {p.name: sha256_text_file(p) for p in sorted((d / "heldout").glob("test_*.py"))} if d.is_dir() else {},
                          "fix_sha256": sha256_text_file(d / "fix.patch") if (d / "fix.patch").exists() else None,
                          "wrong_patches_sha256": {p.name: sha256_text_file(p) for p in sorted((d / "patches").glob("wrong_*.patch"))} if d.is_dir() else {}}
        out["editable_files_sha256"][b] = hashlib.sha256(json.dumps(sorted(EDITABLE_FILES[b])).encode()).hexdigest()
    if spec_dir is not None and Path(spec_dir).is_dir():
        out["c0_packages"] = {b: sha256_text_file(Path(spec_dir) / b / "C0.txt") for b in V5_BUGS if (Path(spec_dir) / b / "C0.txt").exists()}
    return out


def verify_freeze_v5a(stored: dict, root: Optional[Path] = None, spec_dir: Optional[Path] = None) -> list:
    now = _flatten(compute_freeze_v5a(root, spec_dir, stored.get("freeze_version", FREEZE_V5A_VERSION)))
    old = _flatten(stored)
    return sorted(k for k in set(now) | set(old) if now.get(k) != old.get(k))
