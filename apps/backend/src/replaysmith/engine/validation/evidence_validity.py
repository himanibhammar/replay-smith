"""EVALUATOR-ONLY: does each repair spec's evidence actually point at the seeded defect?

Computed by code from stored specs, ground-truth fix patches and the localization outputs; nothing here is ever
written into an agent-readable package. Discrimination is measured by running the visible test on the buggy and the
fixed application (real uvicorn targets, no model).
"""
from __future__ import annotations

import ast
import json
import re
import tempfile
from pathlib import Path
from typing import Optional

from replaysmith.engine.validation.bugs import BUGS
from replaysmith.engine.validation.ground_truth import repo_root_from
from replaysmith.engine.validation.runners import run_target, run_test_file
from replaysmith.engine.validation.workspace import build_agent_workspace

_LOC = re.compile(r"^- (\S+?):(\d+) score=(\S+) \(tied with (\d+) location\(s\)\)", re.M)


def defect_from_fix_patch(patch_text: str) -> tuple[str, list[int]]:
    """(workspace-relative file, 1-based line numbers in the BUGGY file) of lines the fix removes/changes."""
    path, lines, old = None, [], 0
    for ln in patch_text.splitlines():
        if ln.startswith("--- a/"):
            path = ln[6:].strip()
        elif ln.startswith("@@"):
            old = int(re.match(r"@@ -(\d+)", ln).group(1)) - 1
        elif ln.startswith("+++") or path is None:
            continue
        elif ln.startswith("-"):
            old += 1
            lines.append(old)
        elif ln.startswith("+"):
            pass
        else:
            old += 1
    return path, lines


def enclosing_function(source: str, line: int) -> Optional[str]:
    best = None
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.lineno <= line <= (n.end_lineno or n.lineno):
            if best is None or n.lineno >= best.lineno:
                best = n
    return best.name if best else None


_ORACLE = re.compile(r"file (\S+), function (\w+)\(\)")


def named_locations(task_message: str) -> list[dict]:
    locs = [{"file": m[0], "line": int(m[1]), "score": m[2], "tied_with": int(m[3])} for m in _LOC.findall(task_message)]
    locs += [{"file": m[0], "line": None, "function": m[1], "oracle": True} for m in _ORACLE.findall(task_message)]   # C2
    return locs


def _norm_file(p: str) -> str:
    p = p.replace("\\", "/")
    return p.split("src/", 1)[-1]


def defect_truth(root: Path, bid: str, buggy_ws: Path) -> dict:
    g = root / "storage/benchmarks/ground_truth" / bid
    if bid == "BUG-001":                         # runtime flag, no fix patch: defect lines come from the localization benchmark
        rep = json.loads((root / "storage/benchmarks/localization/loc_demoshop_bug001_report.json").read_text(encoding="utf-8"))
        k = rep["known_defect_evaluation"]
        file, lines = "src/" + k["defect_file"], list(k["defect_lines"])
    else:
        file, lines = defect_from_fix_patch((g / "fix.patch").read_text(encoding="utf-8"))
    src = (buggy_ws / file).read_text(encoding="utf-8")
    return {"file": file, "lines": lines, "function": enclosing_function(src, lines[0])}


def loc_stats(root: Path, bid: str) -> dict:
    if bid == "BUG-001":
        t = json.loads((root / "storage/benchmarks/localization/loc_demoshop_bug001_report.json").read_text(encoding="utf-8"))["tie_aware_evaluation"]
    else:
        t = json.loads((root / f"storage/benchmarks/ground_truth/{bid}/pipeline_results.json").read_text(encoding="utf-8"))["localization"]["tie_aware"]
    return {"defect_ranked": t.get("deterministic_display_rank") is not None, "rank_interval": t.get("rank_interval"),
            "tie_group_size": t.get("tie_group_size"), "in_top_tie_group": t.get("in_top_tie_group")}


def discrimination(root: Path, bid: str, test_file: Path, buggy_ws: Path, fixed_ws: Path) -> dict:
    out = {}
    for name, ws, bm in (("buggy", buggy_ws, BUGS[bid].runtime_flag), ("fixed", fixed_ws, False)):
        with run_target(ws, bm) as url:
            r = run_test_file(test_file, url, ws, bm)
        out[name] = {"passed": r.passed, "failed": r.failed, "errors": r.errors}
    out["discriminates"] = out["buggy"]["failed"] > 0 and out["buggy"]["errors"] == 0 and out["fixed"]["failed"] == 0 \
        and out["fixed"]["errors"] == 0 and out["fixed"]["passed"] > 0
    return out


def compute(root: Optional[Path] = None, test_files: Optional[dict] = None, with_discrimination: bool = True,
            spec_dir: Optional[Path] = None, conditions: tuple = ("C0", "C1")) -> dict:
    from replaysmith.engine.repair.ablation_specs import TEST_FILES
    root = root or repo_root_from()
    test_files = test_files or {k: root / v for k, v in TEST_FILES.items()}
    tmp = Path(tempfile.mkdtemp(prefix="evv_"))
    fixed_ws = build_agent_workspace(tmp / "fixed")
    pool = {p.relative_to(fixed_ws).as_posix() for p in (fixed_ws / "src/demo_shop/services").glob("*.py") if p.name != "__init__.py"}
    rows = {}
    for bid, bug in BUGS.items():
        patch = root / bug.inject_patch if bug.inject_patch else None
        buggy_ws = build_agent_workspace(tmp / f"buggy_{bid}", bug_patch=patch)
        truth = defect_truth(root, bid, buggy_ws)
        sdir = (spec_dir or root / "storage/benchmarks/ablation_specs") / bid
        disc = discrimination(root, bid, test_files[bid], buggy_ws, fixed_ws) if with_discrimination else None
        row = {"defect": truth, "defect_file_in_editable_scope": truth["file"] in pool, "localization": loc_stats(root, bid),
               "visible_test_discrimination": disc, "conditions": {}}
        for c in conditions:
            spec = json.loads((sdir / f"{c}.json").read_text(encoding="utf-8"))
            locs = named_locations(spec["task_message"])
            src = (buggy_ws / truth["file"]).read_text(encoding="utf-8")
            hit_file = [l for l in locs if "src/" + _norm_file(l["file"]) == truth["file"] or _norm_file(l["file"]) == _norm_file(truth["file"])]
            hit_func = [l for l in hit_file if (l.get("function") if l["line"] is None else enclosing_function(src, l["line"])) == truth["function"]]
            row["conditions"][c] = {
                "names_any_location": bool(locs), "named_locations": locs,
                "named_file_contains_defect": bool(hit_file), "named_function_contains_defect": bool(hit_func),
                "named_line_is_defect_line": any(l["line"] in truth["lines"] for l in locs if l["line"] is not None),
                "has_failing_test_section": "test_assertions" in spec["sections"],
                "evidence_contains_defect": bool(hit_func)}
        rows[bid] = row
    return rows
