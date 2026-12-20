"""Pre-attempt leak scan for v5 agent workspaces.

Everything it looks for is derived AT RUNTIME from the evaluator-side data (reference fixes, injection patches, wrong
patches, held-out suites) under ``storage/benchmarks/ground_truth_v5`` and from the v4 ground-truth area; nothing about a
specific bug is hard-coded. Findings are returned as human-readable strings; ``assert_v5_workspace_clean`` raises
``V5LeakError`` so an attempt aborts before any model request.
"""
from __future__ import annotations

import ast
import hashlib
import re
import subprocess
from pathlib import Path
from typing import Iterable, List, Optional, Set

from replaysmith.engine.validation.ground_truth import ground_truth_dir, repo_root_from

_TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".toml", ".ini", ".cfg", ".patch", ".diff", ".yml", ".yaml", ".har"}
# generic benchmark markers (not bug specific): a clean workspace has none of these
_MARKER_PATTERNS = [
    (re.compile(r"\bbug_mode\b|\bBUG_MODE\b|\bis_buggy\b", re.I), "seeded-bug switch"),
    (re.compile(r"\b(?:BUG|HB|TB)-\d{3}\b"), "benchmark bug id"),
    (re.compile(r"\b(?:BUGGY|FIXED)\b"), "BUGGY/FIXED marker"),
    (re.compile(r"seeded[ _-]?bug|benchmark annotation|GROUND_TRUTH_EVALUATOR_ONLY|held-?out", re.I), "benchmark annotation"),
]
class V5LeakError(RuntimeError):
    """Raised when evaluator-only or benchmark-revealing material is reachable from an agent workspace."""


def _h(data: bytes) -> str:
    """SHA-256 with line endings normalised, so a copy saved with CRLF is still recognised."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", line.strip())


def _contains_block(file_lines: List[str], block: List[str]) -> bool:
    n = len(block)
    return bool(n) and any(file_lines[i:i + n] == block for i in range(0, len(file_lines) - n + 1))


def _patch_images(patch_text: str) -> List[tuple]:
    """(path, pre-image lines, post-image lines) for every hunk of a unified diff, whitespace-normalised."""
    out, path, pre, post = [], None, None, None

    def flush():
        if path is not None and pre is not None and (pre != post):
            out.append((path, [x for x in pre if x], [x for x in post if x]))

    for ln in patch_text.splitlines():
        if ln.startswith("+++ "):
            flush()
            path, pre, post = ln[4:].strip().removeprefix("b/"), None, None
        elif ln.startswith("@@"):
            flush()
            pre, post = [], []
        elif pre is not None and ln.startswith("+"):
            post.append(_norm(ln[1:]))
        elif pre is not None and ln.startswith("-"):
            pre.append(_norm(ln[1:]))
        elif pre is not None and ln.startswith(" "):
            pre.append(_norm(ln[1:]))
            post.append(_norm(ln[1:]))
    flush()
    return out


def _heldout_symbols(path: Path) -> Set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_") and len(n.name) >= 20}


def _evaluator_material(root: Path, bug_id: Optional[str]) -> dict:
    gt5 = root / "storage" / "benchmarks" / "ground_truth_v5"
    out = {"fix_images": [], "heldout_names": set(), "heldout_files": set(), "patch_files": set(), "patch_hashes": set()}
    if gt5.is_dir():
        for bug_dir in sorted(p for p in gt5.iterdir() if p.is_dir() and (bug_id is None or p.name == bug_id)):
            for p in [bug_dir / "fix.patch", *sorted((bug_dir / "patches").glob("*.patch"))]:
                if p.is_file():
                    out["patch_files"].add(p.name)
                    out["patch_hashes"].add(_h(p.read_bytes()))
                    if p.name == "fix.patch":
                        for img in _patch_images(p.read_text(encoding="utf-8", errors="ignore")):
                            out["fix_images"].append((bug_dir.name, *img))
            for kind in ("heldout", "visible"):
                for t in sorted((bug_dir / kind).glob("test_*.py")):
                    out["heldout_files"].add(t.name)
                    if kind == "heldout":
                        out["heldout_names"] |= _heldout_symbols(t)
    try:
        gt4 = ground_truth_dir(root)
        for t in sorted(gt4.glob("*/heldout/test_heldout_*.py")):
            out["heldout_files"].add(t.name)
            out["heldout_names"] |= _heldout_symbols(t)
        for p in sorted(gt4.glob("*/patches/*.patch")) + sorted(gt4.glob("*/fix.patch")):
            out["patch_files"].add(p.name)
    except Exception:
        pass
    return out


def find_v5_leaks(workspace: Path, repo_root: Optional[Path] = None, bug_id: Optional[str] = None, extra_paths: Iterable[Path] = (),
                  include_git: bool = False) -> List[str]:
    root = repo_root or repo_root_from()
    ws = Path(workspace).resolve()
    ev = _evaluator_material(root, bug_id)
    findings: List[str] = []
    targets = [p for p in ws.rglob("*") if p.is_file() and (include_git or ".git" not in p.relative_to(ws).parts)]
    for p in targets:
        rel = p.relative_to(ws).as_posix()
        if p.name in ev["heldout_files"] or p.name in ev["patch_files"]:
            findings.append(f"evaluator file name in workspace: {rel}")
        if p.suffix not in _TEXT_SUFFIXES or p.stat().st_size > 2_000_000:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for rx, label in _MARKER_PATTERNS:
            m = rx.search(text)
            if m:
                findings.append(f"{label} in {rel}: '{m.group(0)}'")
        for name in ev["heldout_names"]:
            if name in text:
                findings.append(f"held-out test name in {rel}: {name}")
        if _h(p.read_bytes()) in ev["patch_hashes"]:
            findings.append(f"evaluator patch content in {rel}")
        lines = [_norm(x) for x in text.splitlines()]
        for owner, path, pre, post in ev["fix_images"]:
            # a file that already shows the fixed form of a hunk and no longer the buggy form
            if rel == path and _contains_block(lines, post) and not _contains_block(lines, pre):
                findings.append(f"reference fix for {owner} already applied in {rel}")
    for extra in extra_paths:
        extra = Path(extra)
        if extra.exists() and (extra.resolve() == ws or ws in extra.resolve().parents or extra.resolve() in ws.parents):
            findings.append(f"evaluator path overlaps the workspace: {extra}")
    if include_git and (ws / ".git").is_dir():
        n = subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()
        if n != "1":
            findings.append(f"workspace git history has {n or '?'} commits (expected exactly 1)")
    return findings


def assert_v5_workspace_clean(workspace: Path, repo_root: Optional[Path] = None, bug_id: Optional[str] = None,
                              extra_paths: Iterable[Path] = (), include_git: bool = False) -> None:
    f = find_v5_leaks(workspace, repo_root, bug_id, extra_paths, include_git)
    if f:
        raise V5LeakError("v5 workspace leak scan failed:\n  - " + "\n  - ".join(f))
