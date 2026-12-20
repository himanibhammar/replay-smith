"""v5 agent workspace builder: derived from ``demo-shop-l``, no seeded-bug gate, single-commit history.

Differences from the v4 builder (``workspace.build_agent_workspace``, untouched): it starts from the larger clean
reference app, normalises line endings, optionally applies the injection patch, optionally initialises a git repository
with exactly one commit, and runs the v5 leak scan (derived from evaluator-side data at runtime) before returning.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, Optional

from replaysmith.engine.validation.ground_truth import assert_agent_workspace_clean, repo_root_from
from replaysmith.engine.validation.v5_leakscan import assert_v5_workspace_clean
from replaysmith.engine.validation.v5_registry import APP_DIR
from replaysmith.engine.validation.workspace import apply_patch

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", ".pytest_cache", "*.egg-info", "benchmarks")


def _normalise_line_endings(root: Path) -> None:
    for f in root.rglob("*"):
        if f.is_file() and f.suffix in {".py", ".toml", ".md", ".txt", ".ini", ".cfg", ".json", ".patch"}:
            data = f.read_bytes()
            if b"\r\n" in data:
                f.write_bytes(data.replace(b"\r\n", b"\n"))


def tree_hash(root: Path) -> str:
    """Deterministic SHA-256 over (relative path, file bytes) of every file except .git."""
    h = hashlib.sha256()
    for f in sorted(p for p in Path(root).rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts):
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def build_v5_workspace(dest: Path, repo_root: Optional[Path] = None, bug_patch: Optional[Path] = None, bug_id: Optional[str] = None,
                       init_git: bool = False, scan: bool = True, extra_scan_paths: Iterable[Path] = ()) -> Path:
    root = repo_root or repo_root_from()
    src_root = root / APP_DIR
    dest = Path(dest)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copytree(src_root / "src", dest / "src", ignore=_IGNORE)
    shutil.copytree(src_root / "tests", dest / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(src_root / "pyproject.toml", dest / "pyproject.toml")
    _normalise_line_endings(dest)
    if bug_patch is not None:
        apply_patch(dest, Path(bug_patch))
    assert_agent_workspace_clean(dest, root)
    if scan:
        assert_v5_workspace_clean(dest, root, bug_id=bug_id, extra_paths=extra_scan_paths)
    if init_git:
        _single_commit_repo(dest)
        if scan:
            assert_v5_workspace_clean(dest, root, bug_id=bug_id, extra_paths=extra_scan_paths, include_git=True)
    return dest


def _single_commit_repo(ws: Path) -> None:
    def git(*a: str) -> None:
        p = subprocess.run(["git", "-c", "core.autocrlf=false", *a], cwd=ws, capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"git {' '.join(a)} failed: {p.stderr.strip()[:300]}")
    git("init", "-q")
    git("add", "-A")
    git("-c", "user.name=workspace", "-c", "user.email=workspace@localhost", "commit", "-q", "-m", "workspace baseline")
