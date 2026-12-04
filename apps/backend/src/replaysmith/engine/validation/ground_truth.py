"""Evaluator-only ground truth area, tracked hash manifest and the agent-workspace leak guard."""

import hashlib
import json
import os
from pathlib import Path
from typing import Dict, Iterable, List, Optional

GROUND_TRUTH_REL = Path("storage") / "benchmarks" / "ground_truth"
MANIFEST_REL = Path("docs") / "research" / "ground_truth_manifest.json"
EVALUATOR_BANNER = "GROUND_TRUTH_EVALUATOR_ONLY"

# Path components / names that must never appear inside a directory handed to a repair agent.
FORBIDDEN_DIR_NAMES = {"ground_truth", "heldout", "held_out", "benchmarks", ".git"}
FORBIDDEN_FILE_GLOBS = ("test_heldout*", "*heldout*", "BUG_CATALOG.md", "BUG_00*_*.md", "*ground_truth*", "fix.patch", "*.fix.patch")
_SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules"}


class GroundTruthLeakError(RuntimeError):
    """Raised (loudly) when evaluator-only material is reachable from an agent workspace."""


def repo_root_from(path: Optional[Path] = None) -> Path:
    p = Path(path or __file__).resolve()
    for parent in [p, *p.parents]:
        if (parent / "demo-shop").is_dir() and (parent / "apps").is_dir():
            return parent
    raise RuntimeError("repository root not found")


def ground_truth_dir(repo_root: Optional[Path] = None) -> Path:
    return (repo_root or repo_root_from()) / GROUND_TRUTH_REL


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(repo_root: Optional[Path] = None) -> Dict[str, str]:
    """Relative path (posix) -> sha256 for every file in the ground-truth area (hashes only, no content)."""
    root = ground_truth_dir(repo_root)
    out: Dict[str, str] = {}
    if root.is_dir():
        for f in sorted(root.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                out[f.relative_to(root).as_posix()] = sha256_file(f)
    return out


def write_manifest(repo_root: Optional[Path] = None) -> Path:
    root = repo_root or repo_root_from()
    path = root / MANIFEST_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"files": build_manifest(root)}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def verify_manifest(repo_root: Optional[Path] = None) -> List[str]:
    """Return a list of problems (empty if the evaluator area matches the tracked manifest exactly)."""
    root = repo_root or repo_root_from()
    mpath = root / MANIFEST_REL
    if not mpath.exists():
        return ["manifest missing"]
    tracked = json.loads(mpath.read_text(encoding="utf-8"))["files"]
    current = build_manifest(root)
    problems = [f"missing: {k}" for k in tracked if k not in current]
    problems += [f"unexpected: {k}" for k in current if k not in tracked]
    problems += [f"hash mismatch: {k}" for k in tracked if k in current and tracked[k] != current[k]]
    return problems


def _manifest_hashes(repo_root: Optional[Path]) -> set:
    try:
        root = repo_root or repo_root_from()
    except RuntimeError:
        return set()
    hashes = set(build_manifest(root).values())
    mpath = root / MANIFEST_REL
    if mpath.exists():
        hashes |= set(json.loads(mpath.read_text(encoding="utf-8")).get("files", {}).values())
    return hashes


def find_leaks(
    workspace: Path, repo_root: Optional[Path] = None, extra_hashes: Iterable[str] = (), allow_git: bool = False
) -> List[str]:
    """Inspect a candidate agent workspace; return human-readable violations (empty = clean).

    ``allow_git`` permits a workspace-local ``.git`` (adapter clones need one); its contents are not scanned.
    """
    import fnmatch

    ws = Path(workspace).resolve()
    violations: List[str] = []
    try:
        gt = ground_truth_dir(repo_root).resolve()
    except RuntimeError:
        gt = None
    if gt is not None:
        if ws == gt or gt in ws.parents:
            violations.append(f"workspace IS inside the ground-truth area: {ws}")
        if ws in gt.parents:
            violations.append(f"workspace CONTAINS the ground-truth area: {gt}")
    forbidden_hashes = _manifest_hashes(repo_root) | set(extra_hashes)
    for dirpath, dirnames, filenames in os.walk(ws):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not (allow_git and d == ".git")]
        rel_dir = Path(dirpath).relative_to(ws)
        for d in list(dirnames):
            if d.lower() in FORBIDDEN_DIR_NAMES:
                violations.append(f"forbidden directory: {(rel_dir / d).as_posix()}")
            full = Path(dirpath) / d
            if gt is not None and (Path(os.path.realpath(full)) == gt or gt in Path(os.path.realpath(full)).parents):
                violations.append(f"symlink/junction into ground truth: {(rel_dir / d).as_posix()}")
        for fn in filenames:
            full = Path(dirpath) / fn
            rel = (rel_dir / fn).as_posix()
            if any(fnmatch.fnmatch(fn.lower(), g.lower()) for g in FORBIDDEN_FILE_GLOBS):
                violations.append(f"forbidden file name: {rel}")
            if gt is not None and gt in Path(os.path.realpath(full)).parents:
                violations.append(f"symlink/junction into ground truth: {rel}")
                continue
            try:
                if forbidden_hashes and sha256_file(full) in forbidden_hashes:
                    violations.append(f"content identical to a ground-truth file: {rel}")
                if full.stat().st_size < 2_000_000 and full.suffix in {".py", ".patch", ".diff", ".md", ".json", ".txt"}:
                    if EVALUATOR_BANNER in full.read_text(encoding="utf-8", errors="ignore"):
                        violations.append(f"evaluator banner found in: {rel}")
            except OSError:
                continue
    return violations


def assert_agent_workspace_clean(
    workspace: Path, repo_root: Optional[Path] = None, extra_hashes: Iterable[str] = (), allow_git: bool = False
) -> None:
    """Guard: fail loudly if any evaluator-only material is reachable from ``workspace``."""
    v = find_leaks(workspace, repo_root, extra_hashes, allow_git=allow_git)
    if v:
        raise GroundTruthLeakError("Ground-truth/held-out material reachable from agent workspace:\n  - " + "\n  - ".join(v))
