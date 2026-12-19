"""Real request replay for a live run: the recorded (redacted) workflow is replayed against the local DemoShop reference app, once with the seeded bug
switch ON and once OFF as a control. Uses the engine's replay orchestrator and the sealed `validation.replay_check.WorkspaceProcessEnvironment`
(imported, never edited). Every value written here comes from the replay report; nothing is simulated.

The seeded test password is passed to the engine through an in-memory secret provider only; it is never written to a run folder or an event."""
from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path
from typing import Any, Callable

from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.har import Redactor, _is_sensitive
from replaysmith.workspace_api.runs import RunStore

PORT = 8001
ORIGIN = f"http://127.0.0.1:{PORT}"
WORKSPACE = ROOT / "demo-shop"
MODES = [("buggy", True, "Buggy app (seeded bug switch ON)"), ("fixed", False, "Fixed app (control, bug switch OFF)")]


def port_free(port: int = PORT) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _clip(v: Any, n: int = 300) -> Any:
    if isinstance(v, str):
        return v if len(v) <= n else v[:n] + "…"
    return v


def scrub_interaction(d: dict, red: Redactor) -> dict:
    out = {k: d.get(k) for k in ("sequence_index", "status", "actual_method", "actual_url", "actual_status_code", "duration_ms", "expected_status_code",
                                  "error_classification", "error_detail", "sanitized_request_headers", "sanitized_response_headers")}
    rb = d.get("request_body_summary") or None
    out["request_body"] = rb
    rs = d.get("response_body_summary") or None
    if rs and isinstance(rs.get("preview"), str):
        rs = {**rs, "preview": red.body(rs["preview"], rs.get("mime_type", ""))[:2000]}
    out["response_body"] = rs
    out["extracted_values"] = {k: ("[hidden]" if _is_sensitive(str(k)) else _clip(str(v), 80)) for k, v in (d.get("runtime_values_extracted") or {}).items()}
    out["error_detail"] = _clip(out.get("error_detail"), 400)
    return out


async def _replay_one(art, template, bug_mode: bool, tag: str) -> dict:
    from replaysmith.engine.replay.analysis.replay_orchestrator import ReplayOrchestrator
    from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider
    from replaysmith.engine.replay.models.configuration import ReplayConfiguration
    from replaysmith.engine.validation.replay_check import WorkspaceProcessEnvironment

    env = WorkspaceProcessEnvironment(WORKSPACE, PORT)
    await env.prepare()
    await env.start(bug_mode=bug_mode)
    try:
        if not await env.wait_ready(timeout_seconds=40):
            raise RuntimeError("the local DemoShop target did not become ready")
        pw = "AlicePassword123!"          # seeded test credential of the reference app (project fixture), kept in memory only
        cfg = ReplayConfiguration(replay_id=tag, workflow_id=template.workflow_id, authorized_target_origin=ORIGIN, secret_bindings={"password": pw}, allow_local_sandbox=True)
        rep = await ReplayOrchestrator(artifact_store=art).execute_replay(workflow=template, config=cfg, secret_provider=InMemorySecretProvider({"password": pw}),
                                                                           environment=env, bug_mode=bug_mode, persist_report=False)
    finally:
        await env.stop()
    d = rep.model_dump(mode="json")
    red = Redactor("replay")
    f = rep.observed_failure
    fp = f.fingerprint if f else None
    ex = d["execution"]
    return {
        "assessment": rep.reproduction_assessment, "exec_status": str(ex.get("status")), "duration_ms": ex.get("duration_ms"),
        "attempted": ex.get("interactions_attempted"), "successful": ex.get("interactions_successful"), "failed": ex.get("interactions_failed"), "skipped": ex.get("interactions_skipped"),
        "failure": None if not f else {"category": f.failure_category.value, "http_status": f.http_status, "failing_step": fp.failing_step_index if fp else None,
                                       "failing_path": fp.failing_path if fp else None, "error_pattern": _clip(fp.error_pattern if fp else None, 300), "structural_hash": fp.structural_hash if fp else None},
        "diagnostics": [_clip(x, 300) for x in (d.get("diagnostics") or [])[:20]],
        "interactions": [scrub_interaction(i, red) for i in d["interaction_results"]],
    }


def run_replays(store: RunStore, run_id: str, cancelled: Callable[[], bool]) -> None:
    """Called from the runner thread after ingestion. Writes replay.json and emits one event per replayed interaction."""
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore

    run = store.get(run_id)
    wid = run["stages"]["workflow"]["summary"]["workflow_id"]
    rdir = store._dir(run_id)
    art = WorkflowArtifactStore(base_dir=rdir / "engine_store")
    template = art.load_template(wid)
    if template is None:
        raise RuntimeError("workflow template artifact is missing")
    if not port_free():
        raise RuntimeError(f"port {PORT} is already in use; the replay target needs it")
    store.set_stage(run_id, "replay", "running", note="replaying the recorded requests against the local DemoShop reference app (HTTP, no browser)")
    results = []
    for key, bug_mode, label in MODES:
        if cancelled():
            break
        store.append_event(run_id, "replay_started", "replay", {"mode": key, "label": label})
        res = asyncio.run(_replay_one(art, template, bug_mode, f"{run_id}-{key}"))
        res.update(mode=key, label=label, bug_mode=bug_mode)
        results.append(res)
        for i in res["interactions"]:
            store.append_event(run_id, "replay_step", "replay", {"mode": key, "index": i["sequence_index"], "status": i["status"], "method": i["actual_method"],
                                                                 "http_status": i["actual_status_code"], "duration_ms": round(i["duration_ms"] or 0, 1)})
        store.append_event(run_id, "replay_finished", "replay", {"mode": key, "assessment": res["assessment"], "http_status": (res["failure"] or {}).get("http_status")})
    (rdir / "replay.json").write_text(json.dumps({"replays": results}, indent=1), encoding="utf-8")
    buggy = next((r for r in results if r["mode"] == "buggy"), None)
    fixed = next((r for r in results if r["mode"] == "fixed"), None)
    summ = {"buggy_assessment": buggy and buggy["assessment"], "buggy_http_status": buggy and (buggy["failure"] or {}).get("http_status"),
            "fixed_assessment": fixed and fixed["assessment"], "fixed_failed_steps": fixed and fixed["failed"], "interactions": len(buggy["interactions"]) if buggy else 0}
    note = ("The seeded bug switch is a property of DemoShop's main tree (BUG-001). A HAR recorded against a different defect may legitimately report NOT_REPRODUCED here."
            if buggy and buggy["assessment"] != "REPRODUCED" else "")
    store.set_stage(run_id, "replay", "completed", summary=summ, note=note, artifacts=["replay.json"])
