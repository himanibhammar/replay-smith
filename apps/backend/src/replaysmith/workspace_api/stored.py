"""Stored analyses: runs materialised from result files that already exist. Every event is `source: stored` with the artifact path, mtime and sha256.

Only allow-listed result keys are read. `known_defect`, `tie_aware`, `defect_distinguishable` and anything under held-out/fix directories are never read."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.runs import RunStore
from replaysmith.workspace_api.runner import BLOCKED_AT_CREATION

BUGS = {
    "BUG-001": {"title": "Checkout returns a server error after a fixed coupon is applied", "target": "demoshop", "har": "apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har",
                "issue": "A fixed 200 coupon applied to a cart worth 1200 leads to an incorrect discount and a failing checkout."},
    "BUG-002": {"title": "Cannot add the last available unit of a product to the cart", "target": "demoshop", "har": "apps/backend/tests/fixtures/har/demoshop_bug002_last_unit.har",
                "issue": "Adding the last available unit of a product is rejected as insufficient stock."},
    "BUG-003": {"title": "Product shows out of stock after a single purchase", "target": "demoshop", "har": "apps/backend/tests/fixtures/har/demoshop_bug003_stock_double_deduct.har",
                "issue": "After one purchase the product's stock drops by more than the quantity bought."},
}
KEYS = {
    "reproduction": ["assessment", "category", "http_status", "failing_step", "failing_path", "error_pattern", "structural_hash"],
    "replaydd": ["original", "minimized", "kept", "is_1_minimal", "evaluations", "oracle_executions", "target_failures", "different_failures", "invalid_avoided"],
    "necessity": ["roles", "distribution", "experiments"],
    "synthesis": ["steps", "verification", "discriminating", "quality", "quality_reasons"],
    "localization": ["failing", "passing", "spectrum_adequacy", "top1", "top_tie_group"],
}


def stored_id(bug: str) -> str:
    return "ST-" + bug.replace("BUG-", "BUG")


def _ref(path: Path) -> dict:
    b = path.read_bytes()
    return {"path": path.relative_to(ROOT).as_posix(), "mtime": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "sha256_short": hashlib.sha256(b).hexdigest()[:12]}


def _pick(d: Optional[dict], keys: list) -> dict:
    return {k: d[k] for k in keys if isinstance(d, dict) and k in d}


def available() -> list[dict]:
    out = []
    for bug, m in BUGS.items():
        p = ROOT / "storage/benchmarks/ground_truth" / bug / "pipeline_results.json"
        out.append({"key": bug, "id": stored_id(bug), "title": m["title"], "target": m["target"], "available": p.is_file() and (ROOT / m["har"]).is_file()})
    return out


def open_stored(store: RunStore, bug: str) -> dict:
    """Idempotent: returns the existing run if it was materialised before."""
    if bug not in BUGS:
        raise KeyError(bug)
    rid = stored_id(bug)
    if store.exists(rid):
        return store.get(rid)
    m = BUGS[bug]
    g = ROOT / "storage/benchmarks/ground_truth" / bug
    pr = json.loads((g / "pipeline_results.json").read_text(encoding="utf-8"))
    f27 = g / "pipeline_results_27d.json"
    pr27 = json.loads(f27.read_text(encoding="utf-8")) if f27.is_file() else {}
    har = ROOT / m["har"]
    inputs = {"har": {"filename": har.name, "size_bytes": har.stat().st_size, "sha256": hashlib.sha256(har.read_bytes()).hexdigest(), "upload_id": None, "source": "repository fixture"},
              "repository": {"id": "local:demoshop", "display": "DemoShop (reference application)", "kind": "local_fixture", "branch": "main"},
              "issue": m["issue"], "title": m["title"], "config": {"flow_mode": "v1", "timeout_seconds": 300}, "target": m["target"], "bug_id": bug}
    init = {s: {"status": st, "note": note} for s, (st, note) in BLOCKED_AT_CREATION.items()}
    run = store.create(inputs=inputs, scope="stored_analysis", mode="stored", run_id=rid, initial_stages=init)
    pr_ref = _ref(g / "pipeline_results.json")
    n = len(pr.get("interactions", []))
    store.set_stage(rid, "har_ingestion", "completed", source="stored", summary={"entries": n}, artifacts=[_ref(har)], emit=False)
    store.append_event(rid, "stored_import", "har_ingestion", {"entries": n, "artifact": _ref(har)}, "stored")
    store.set_stage(rid, "workflow", "completed", source="stored", summary={"interactions": n}, artifacts=[pr_ref])
    store.set_stage(rid, "dependency_inference", "unavailable", source="stored", note="The dependency graph was not stored with this result; it will be recomputed from the HAR in a later phase.")
    mapping = {"replay": ("reproduction", "completed"), "minimization": ("replaydd", "completed"), "necessity": ("necessity", "completed"),
               "synthesis": ("synthesis", "completed"), "localization": ("localization", "completed")}
    for stage, (key, status) in mapping.items():
        src = pr27 if key == "synthesis" and pr27.get(key) else pr
        d = src.get(key)
        if not d and key == "localization" and bug == "BUG-001":
            lp = ROOT / "storage/benchmarks/localization/loc_demoshop_bug001_report.json"
            if lp.is_file():
                rep = json.loads(lp.read_text(encoding="utf-8"))
                t0 = rep["rankings"][0]
                store.set_stage(rid, stage, status, source="stored", artifacts=[_ref(lp)],
                                summary={"failing": rep["evidence_summary"]["failing_executions_count"], "passing": rep["evidence_summary"]["passing_executions_count"], "spectrum_adequacy": rep["evidence_summary"]["spectrum_adequacy"],
                                         "top1": f"{t0['file_path']}:{t0['line_number']}", "top_tie_group": rep["discrimination_summary"]["highest_scoring_tie_group_size"]},
                                note="Canonical localization report. Many statements tie for the top score.")
                continue
        if not d:
            store.set_stage(rid, stage, "unavailable", source="stored", note=f"No stored {key} result for this bug.")
            continue
        summ = _pick(d, KEYS[key])
        note = ""
        if key == "necessity":
            note = "TRIGGER is retired and was never emitted; labels shown are the ones the engine emitted."
        if key == "synthesis":
            note = "Visible test quality: " + str(summ.get("quality")) + ("; the 27D verifier fix is applied." if src is pr27 else "; pre-27D verifier result, see docs/research/PROMPT27D_EVIDENCE_VALIDITY.md.")
        store.set_stage(rid, stage, status, source="stored", summary=summ, note=note, artifacts=[_ref(g / ("pipeline_results_27d.json" if src is pr27 else "pipeline_results.json"))])
    store.append_event(rid, "run_completed", None, {"scope": "stored_analysis"}, "stored")
    store.update(rid, overall_status="completed")
    return store.get(rid)
