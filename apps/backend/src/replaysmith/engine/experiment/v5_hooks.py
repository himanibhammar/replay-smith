"""v5 additions used by the orchestrator: bug registry dispatch, multi-file defect truth, baseline hash, patch-text store, attribution.

Everything here is additive. For the v4 bugs (BUG-001..003) the orchestrator never calls into this module's v5 branches, so v4
behaviour is byte-identical when the old path is selected.
"""
from __future__ import annotations

import contextlib
import hashlib
from pathlib import Path
from typing import Iterator, Optional

from replaysmith.engine.validation.v5_registry import DEFECT_FILES, V5_BUGS


def is_v5(bug: str) -> bool:
    return bug in V5_BUGS


def defect_locations(root: Path, bug: str, ws: Path) -> list:
    """Evaluator-side [{file, function}] for every file the reference fix touches (a multi-file defect has several)."""
    import ast
    from replaysmith.engine.validation.v5_registry import reference_fix
    out, path, lines, old = [], None, [], 0
    for ln in reference_fix(bug, root).read_text(encoding="utf-8").splitlines() + ["--- a/__end__"]:
        if ln.startswith("--- a/"):
            if path and lines:
                src = (ws / path).read_text(encoding="utf-8")
                best = None
                for n in ast.walk(ast.parse(src)):
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= lines[0] <= (n.end_lineno or n.lineno):
                        if best is None or n.lineno >= best.lineno:
                            best = n
                out.append({"file": path, "function": best.name if best else None})
            path, lines = ln[6:].strip(), []
        elif ln.startswith("@@"):
            import re
            m = re.match(r"@@ -(\d+)", ln)
            old = int(m.group(1)) if m else 0
        elif ln.startswith("-") and not ln.startswith("---"):
            lines.append(old); old += 1
        elif ln.startswith(" "):
            old += 1
    return out


def baseline_tree_hash(ws: Path) -> str:
    from replaysmith.engine.validation.v5_workspace import tree_hash
    return tree_hash(ws)


def store_patch_text(patch_dir: Optional[Path], run_id: str, text: str) -> Optional[str]:
    """Evaluator-side copy of the final patch (git-ignored directory; never agent-readable). Returns the SHA-256 of the text."""
    if not text:
        return None
    if patch_dir is not None:
        Path(patch_dir).mkdir(parents=True, exist_ok=True)
        (Path(patch_dir) / f"{run_id}.patch").write_text(text, encoding="utf-8", newline="\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@contextlib.contextmanager
def attributed(experiment_id: Optional[str], bug: str, arm: str) -> Iterator[None]:
    """Wire the runner's per-attempt registration to the usage logger, so no v5 row is 'unattributed'."""
    from replaysmith.engine.budget import usage_log
    usage_log.register_run(experiment_id or "v5", bug, arm)
    try:
        yield
    finally:
        usage_log.clear_run()
