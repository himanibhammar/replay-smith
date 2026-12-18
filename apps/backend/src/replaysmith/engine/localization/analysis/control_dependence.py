"""Control-dependence propagation of spectrum suspiciousness (opt-in; see docs/research/PREREG_http_class_improvement.md).

Why: when a defect is a wrong *predicate* (an `if`/`while` test), the statements guarded by the predicate (its consequences) execute in exactly the same
failing and passing runs as the predicate plus the runs where the predicate went the other way, so spectrum-based scores rank the consequences at or above the
predicate (measured on BUG-002: the guarded lines 79/80/82 score 0.816 against 0.577 for the predicate on line 78).

Rule (deterministic, AST only): for every `if`/`elif`/`while` statement whose test line was executed, the test line takes the best (score, ef, -ep) among itself and
the lines of the statements directly in its body (not nested deeper, not the `else` branch). The counts ef/ep/nf/np of the best line are copied with the score so
the usual tie-breaking stays meaningful. Lines that were not executed are never created. Nothing else changes: with the flag off this module is not called.
"""

import ast
import logging
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union

from replaysmith.engine.localization.models import SpectrumLocation

logger = logging.getLogger("replaysmith.localization.control_dependence")


def _guarded_lines(source: str) -> Dict[int, List[int]]:
    """Map the line of each if/elif/while test to the first lines of the statements directly in its body."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    result: Dict[int, List[int]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While)):
            result.setdefault(node.lineno, []).extend(stmt.lineno for stmt in node.body)
    return result


def _resolve(file_path: str, source_roots: Sequence[Union[str, Path]]) -> Optional[Path]:
    for root in source_roots:
        candidate = Path(root) / file_path
        if candidate.is_file():
            return candidate
    return None


def propagate_control_dependence(
    locations: List[SpectrumLocation],
    source_roots: Sequence[Union[str, Path]],
) -> List[SpectrumLocation]:
    """Return a new list of locations in which predicate lines inherit the best score of the lines they directly guard."""
    by_file: Dict[str, Dict[int, SpectrumLocation]] = {}
    for loc in locations:
        by_file.setdefault(loc.file_path, {})[loc.line_number] = loc

    out: List[SpectrumLocation] = []
    for file_path, lines in by_file.items():
        resolved = _resolve(file_path, source_roots)
        guarded: Dict[int, List[int]] = {}
        if resolved is not None:
            try:
                guarded = _guarded_lines(resolved.read_text(encoding="utf-8"))
            except OSError:
                guarded = {}
        else:
            logger.debug("control dependence: source for %s not found; leaving scores unchanged", file_path)
        for line_no in sorted(lines):
            own = lines[line_no]
            members: List[SpectrumLocation] = [own] + [lines[g] for g in guarded.get(line_no, []) if g in lines]
            best = max(members, key=lambda m: (m.ochiai_score, m.ef, -m.ep))
            if best is own:
                out.append(own)
            else:
                out.append(own.model_copy(update={
                    "ochiai_score": best.ochiai_score, "ef": best.ef, "ep": best.ep, "nf": best.nf, "np": best.np,
                    "failing_execution_ids": list(best.failing_execution_ids), "passing_execution_ids": list(best.passing_execution_ids),
                }))
    return out
