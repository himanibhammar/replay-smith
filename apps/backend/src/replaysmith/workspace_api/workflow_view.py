"""Workflow graph for the UI: nodes are the recorded interactions, edges are the engine's own inferred value dependencies plus recorded order.

Live runs read the engine store the run already wrote. Stored (benchmark) analyses have no stored dependency graph, so the fixture HAR is redacted and
run through the same engine ingestion and the v1 value analyzer when first asked; the result is cached in the run folder and labelled as computed now,
not as a stored result. Nothing is invented: every edge, score and piece of evidence below is a field of the engine's ValueDependency."""
from __future__ import annotations

import json
from typing import Any

from replaysmith.workspace_api import har as H
from replaysmith.workspace_api import stored
from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.runs import RunStore

PREVIEW = 60
SENSITIVE_LOC = {"REQUEST_HEADER", "RESPONSE_HEADER", "COOKIE"}


def _clip(s: Any, n: int = PREVIEW) -> str | None:
    if s is None:
        return None
    s = str(s)
    return s if len(s) <= n else s[:n] + "…"


def _kind(cls: str, same: bool) -> str:
    if cls == "PROTECTED_CREDENTIAL":
        return "credential"
    if cls == "AMBIGUOUS_CANDIDATE":
        return "ambiguous"
    return "data"


def _ensure_engine_store(store: RunStore, run: dict):
    from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer

    rdir = store._dir(run["id"])
    art = WorkflowArtifactStore(base_dir=rdir / "engine_store")
    meta = rdir / "workflow_meta.json"
    if meta.is_file():
        return art, json.loads(meta.read_text(encoding="utf-8")), "stored_engine_store"
    summ = run["stages"]["workflow"].get("summary") or {}
    if summ.get("workflow_id"):
        mode = (run["stages"]["dependency_inference"].get("summary") or {}).get("flow_mode", "v1")
        return art, {"workflow_id": summ["workflow_id"], "flow_mode": mode, "origin": "live"}, "live"
    bug = run["inputs"].get("bug_id")
    if bug not in stored.BUGS:
        raise KeyError("no recorded session for this analysis")
    doc = H.redact(H.parse((ROOT / stored.BUGS[bug]["har"]).read_bytes()), "wf")[0]
    res = WorkflowIngestionService(store=art).ingest_har(json.dumps(doc), name=run["id"], persist=True)
    if not res.is_successful:
        raise RuntimeError("ingestion of the fixture HAR failed")
    WorkflowValueAnalyzer(artifact_store=art, flow_mode="v1").analyze_by_id(res.workflow_id, persist=True)
    m = {"workflow_id": res.workflow_id, "flow_mode": "v1", "origin": "computed_now_from_fixture"}
    meta.write_text(json.dumps(m), encoding="utf-8")
    return art, m, "computed_now"


def build(store: RunStore, run_id: str) -> dict:
    run = store.get(run_id)
    try:
        art, meta, how = _ensure_engine_store(store, run)
    except KeyError:
        return {"run_id": run_id, "available": False, "reason": "No recorded session exists for this analysis, so no workflow was reconstructed.", "nodes": [], "edges": [], "unresolved": []}
    wid = meta["workflow_id"]
    template = art.load_template(wid)
    graph = art.load_value_graph(wid)
    if template is None or graph is None:
        return {"run_id": run_id, "available": False, "reason": "The workflow artifacts are not available yet (the ingestion stages have not completed).", "nodes": [], "edges": [], "unresolved": []}
    replay = {}
    rp = store._dir(run_id) / "replay.json"
    if rp.is_file():
        for r in json.loads(rp.read_text(encoding="utf-8"))["replays"]:
            replay[r["mode"]] = {i["sequence_index"]: i["status"].lower() for i in r["interactions"]}
    nodes = []
    for it in template.interactions:
        rq, rs = it.request, it.baseline_response
        nodes.append({"index": it.sequence_index, "method": rq.method, "path": rq.path, "status": getattr(rs, "status_code", None),
                      "placeholders": [p for p in (rq.placeholders_used or [])], "replay": {m: r.get(it.sequence_index) for m, r in replay.items()}})
    n = len(nodes)
    edges = [{"id": f"seq-{i}", "kind": "sequence", "from": i, "to": i + 1} for i in range(n - 1)]
    for d in graph.dependencies:
        cls = d.classification.value
        pr, cr = d.producer_reference, d.consumer_reference
        sens = cls == "PROTECTED_CREDENTIAL" or pr.location_type.value in SENSITIVE_LOC or cr.location_type.value in SENSITIVE_LOC
        edges.append({"id": d.dependency_id, "kind": _kind(cls, d.producer_sequence_index == d.consumer_sequence_index), "classification": cls, "from": d.producer_sequence_index, "to": d.consumer_sequence_index,
                      "confirmed": bool(d.is_confirmed), "confidence": d.confidence_score, "method": d.matching_method, "evidence": [_clip(e, 240) for e in (d.evidence or [])[:8]],
                      "producer": {"location": pr.location_type.value, "path": pr.path}, "consumer": {"location": cr.location_type.value, "path": cr.path},
                      "placeholder": d.placeholder, "value_preview": "[hidden: credential]" if sens else _clip(d.matched_value_preview),
                      "self_edge": d.producer_sequence_index == d.consumer_sequence_index})
    unresolved = []
    for u in graph.unresolved_references[:200]:
        sens = u.location_type.value in SENSITIVE_LOC
        unresolved.append({"step": u.sequence_index, "location": u.location_type.value, "path": u.path, "value_preview": "[hidden]" if sens else _clip(u.raw_representation, 40)})
    counts = {k: sum(e["kind"] == k for e in edges) for k in ("sequence", "credential", "data", "ambiguous")}
    note = ("Computed now from the repository fixture HAR with the engine's v1 value analyzer; the stored benchmark artifacts do not include a dependency graph." if meta.get("origin") == "computed_now_from_fixture" else
            "Value-flow v2 is experimental. Its graph leaves unresolved placeholders in request URLs and cannot be used for regression-test synthesis." if meta.get("flow_mode") == "v2" else "")
    return {"run_id": run_id, "available": True, "workflow_id": wid, "flow_mode": meta.get("flow_mode", "v1"), "source": "live" if meta.get("origin") == "live" else "computed_now", "source_note": note,
            "nodes": nodes, "edges": edges, "edge_counts": counts, "unresolved": unresolved, "statistics": graph.statistics, "diagnostics": [_clip(x, 240) for x in (graph.diagnostics or [])[:20]],
            "legend": {"sequence": "recorded order only", "credential": "a secret value (token or password) reused; value hidden", "data": "a value from an earlier response found in a later request; inferred, not confirmed by replay",
                       "ambiguous": "more than one possible producer; not resolved"}}
