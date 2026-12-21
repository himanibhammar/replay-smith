"""Workspace API (loopback only). Prefix /api/ui. Typed schemas; no host paths, secrets, ground truth or held-out content in any response."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from replaysmith.workspace_api import budget, config, demo_api, har, lab_views, replay_view, repo, research, stored, workflow_view
from replaysmith.workspace_api.runner import BLOCKED_AT_CREATION, Runner
from replaysmith.workspace_api.fsretry import FileLocked
from replaysmith.workspace_api.runs import RunError, RunStore, TERMINAL
from replaysmith.workspace_api.stages import STAGES


class AnalysisConfig(BaseModel):
    flow_mode: Literal["v1", "v2"] = "v1"
    run_replay: bool = True
    timeout_seconds: int = Field(config.DEFAULT_TIMEOUT_S, ge=config.MIN_TIMEOUT_S, le=config.MAX_TIMEOUT_S)


class RepoReq(BaseModel):
    value: str = Field(max_length=300)


class CreateReq(BaseModel):
    upload_id: str = Field(max_length=32)
    repository: str = Field(max_length=300)
    branch: Optional[str] = Field(None, max_length=100)
    issue: str = Field(max_length=config.MAX_ISSUE_CHARS + 500)
    config: AnalysisConfig = AnalysisConfig()


async def read_limited(request: Request, limit: int) -> bytes:
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > limit:
        raise HTTPException(413, f"file is larger than the {limit // (1024 * 1024)} MB limit")
    size, chunks = 0, []
    async for c in request.stream():
        size += len(c)
        if size > limit:
            raise HTTPException(413, f"file is larger than the {limit // (1024 * 1024)} MB limit")
        chunks.append(c)
    return b"".join(chunks)


def create_app(runs_dir: Optional[Path] = None, github_fetch=None, demo_dir: Optional[Path] = None) -> FastAPI:
    app = FastAPI(title="ReplaySmith workspace API", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=config.FRONTEND_ORIGINS, allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Last-Event-ID"])
    store = RunStore(runs_dir or config.RUNS_DIR)
    runner = Runner(store)
    app.state.store, app.state.runner = store, runner
    fetch = github_fetch if github_fetch is not None else repo.fetch_public_metadata
    demo_router = demo_api.build_router(demo_dir)
    app.include_router(demo_router)
    app.state.demo = demo_router.state

    @app.exception_handler(RunError)
    async def _run_err(_, exc: RunError):
        return JSONResponse({"error": str(exc)}, status_code=404 if "unknown" in str(exc) else 400)

    @app.exception_handler(FileLocked)
    async def _locked(_, exc: FileLocked):
        return JSONResponse({"error": str(exc), "retry": True}, status_code=503, headers={"Retry-After": "1"})

    @app.exception_handler(RequestValidationError)
    async def _validation_err(_, exc: RequestValidationError):
        # FastAPI's default body echoes the submitted input; a token or key posted by mistake must never come back, so only the location and message are returned.
        return JSONResponse({"detail": [{"loc": [str(x) for x in e.get("loc", [])], "msg": str(e.get("msg", "invalid")), "type": str(e.get("type", ""))} for e in exc.errors()]}, status_code=422)

    @app.get("/api/ui/health")
    async def health():
        return {"ok": True, "runner": runner.state(), "version": 1}

    @app.get("/api/ui/capabilities")
    async def capabilities():
        return {"stages": STAGES, "caveats": research.stage_caveats(), "browser_capture": {"available": False,
                "reason": "ReplaySmith replays HTTP requests. The reference applications are API-only and no browser capture (screenshots, DOM, video) exists in this checkout."},
                "supported_targets": [{"id": k, "name": v["name"]} for k, v in repo.LOCAL_FIXTURES.items()]}

    @app.get("/api/ui/research-status")
    async def research_status():
        return research.claims()

    @app.get("/api/ui/settings")
    async def settings():
        # Presence of non-secret flags only. The Gemini key is read only by the budget proxy process, so this API deliberately does not look at it.
        return {"github_token_present": "GITHUB_TOKEN" in os.environ, "github_read_enabled": repo.github_read_enabled(),
                "gemini_key": "not inspected by the UI backend (read only by the budget proxy process; see scripts/preflight_real_run.ps1)",
                "model_calls": "none: repair is deferred", "bind": f"{config.HOST}:{config.PORT}"}

    @app.get("/api/ui/budget")
    async def budget_panel():
        return budget.panel()

    # ---- input validation
    @app.post("/api/ui/har/validate")
    async def har_validate(request: Request, filename: str = "upload.har"):
        raw = await read_limited(request, config.MAX_HAR_BYTES)
        rep, doc = har.report(raw, filename)
        if doc is None:
            return {**rep, "upload_id": None}
        salt = secrets.token_hex(8)
        red, n = har.redact(doc, salt)
        uid = secrets.token_hex(8)
        rep = {**rep, "redactions": n, "upload_id": uid, "stored": "redacted copy only"}
        store.save_upload(uid, red, rep)
        return rep

    @app.post("/api/ui/repo/validate")
    async def repo_validate(body: RepoReq):
        return repo.validate(body.value, fetch)

    # ---- analyses
    @app.get("/api/ui/analyses")
    async def list_analyses():
        return {"analyses": [{k: r[k] for k in ("id", "created_at", "updated_at", "mode", "scope", "overall_status", "current_stage", "queue_position")}
                             | {"title": r["inputs"].get("title") or (r["inputs"].get("issue", "")[:100]), "repository": r["inputs"].get("repository", {}).get("display"),
                                "target": r["inputs"].get("target"),
                                "last_completed_stage": next((s for s in reversed(list(r["stages"])) if r["stages"][s]["status"] == "completed"), None)}
                             for r in store.list()], "stats": store.stats(), "runner": runner.state()}

    @app.get("/api/ui/analyses/stored")
    async def stored_list():
        return {"available": stored.available()}

    @app.post("/api/ui/analyses/stored/{bug}")
    async def stored_open(bug: str):
        if bug not in stored.BUGS:
            raise HTTPException(404, "unknown stored analysis")
        return stored.open_stored(store, bug)

    @app.post("/api/ui/analyses", status_code=201)
    async def create(body: CreateReq):
        up = store.load_upload(body.upload_id)
        rep = up["report"]
        issue = "".join(ch for ch in body.issue if ch == "\n" or ch >= " ").strip()
        if len(issue) < 10:
            raise HTTPException(422, "Describe the issue in at least a sentence (10 characters).")
        if len(issue) > config.MAX_ISSUE_CHARS:
            raise HTTPException(422, f"The description is longer than {config.MAX_ISSUE_CHARS} characters.")
        rv = repo.validate(body.repository, fetch)
        if not rv["valid"]:
            raise HTTPException(422, "; ".join(rv["errors"]))
        compat = rep["target"]
        live = bool(compat["supported"])
        full = live and rv["kind"] == "local_fixture" and rv.get("target") == compat["target"]
        inputs = {"har": {"filename": rep["filename"], "size_bytes": rep["size_bytes"], "sha256": rep["sha256"], "upload_id": body.upload_id, "entries": rep["entries"],
                          "relevant_entries": rep["relevant_entries"], "redactions": rep.get("redactions", 0), "target": compat, "warnings": rep["warnings"]},
                  "repository": {"id": rv["id"], "display": rv["display"], "kind": rv["kind"], "branch": body.branch or rv.get("default_branch"), "access_status": rv["access_status"],
                                 "analysable": rv["analysable"]},
                  "issue": issue, "config": body.config.model_dump(), "target": compat["target"], "full_pipeline_possible": full}
        if not live:
            run = store.create(inputs=inputs, scope="validated_only", mode="live", initial_stages={s["id"]: {"status": "unavailable", "note": compat["reason"]} for s in STAGES})
            store.append_event(run["id"], "log", None, {"message": compat["reason"], "level": "warning"})
            store.update(run["id"], overall_status="not_analysable")
            return {**store.get(run["id"]), "analysable": False}
        init = {s: {"status": st, "note": note} for s, (st, note) in BLOCKED_AT_CREATION.items()}
        scope = "ingestion_and_replay" if (compat["target"] == "demoshop" and body.config.run_replay) else "ingestion_only"
        run = store.create(inputs=inputs, scope=scope, mode="live", initial_stages=init)
        store.append_event(run["id"], "har_validated", "har_ingestion", {"entries": rep["entries"], "relevant": rep["relevant_entries"], "target": compat["target"], "redactions": rep.get("redactions", 0)})
        return {**runner.submit(run["id"]), "analysable": True}

    @app.get("/api/ui/analyses/{run_id}")
    async def get_analysis(run_id: str):
        return store.get(run_id)

    @app.get("/api/ui/analyses/{run_id}/replay")
    async def get_replay(run_id: str):
        return replay_view.build(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/workflow")
    async def get_workflow(run_id: str):
        return workflow_view.build(store, run_id)

    @app.get("/api/ui/lab/minimization")
    async def lab_minimization():
        return lab_views.lab_index()

    @app.get("/api/ui/lab/trace/{alg}")
    async def lab_trace(alg: str):
        try:
            return lab_views.lab_trace(alg)
        except KeyError:
            raise HTTPException(404, "unknown algorithm")

    @app.get("/api/ui/analyses/{run_id}/algorithms")
    async def get_algorithms(run_id: str):
        return lab_views.algorithms(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/tests")
    async def get_tests(run_id: str):
        return lab_views.tests_view(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/localization")
    async def get_localization(run_id: str):
        return lab_views.localization_view(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/repair")
    async def get_repair(run_id: str):
        return lab_views.repair_view(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/delivery")
    async def get_delivery(run_id: str):
        return lab_views.delivery_view(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/report")
    async def get_report(run_id: str, format: str = "json"):
        if format == "md":
            from fastapi.responses import PlainTextResponse
            return PlainTextResponse(lab_views.report_view(store, run_id, markdown=True), media_type="text/markdown", headers={"Content-Disposition": f'attachment; filename="{run_id}-report.md"'})
        return lab_views.report_view(store, run_id)

    @app.get("/api/ui/analyses/{run_id}/events")
    async def get_events(run_id: str, after: int = 0, limit: int = 1000):
        evs = store.events(run_id, max(0, after), max(1, min(limit, 5000)))
        return {"events": evs, "last_seq": evs[-1]["seq"] if evs else after, "terminal": store.get(run_id)["overall_status"] in TERMINAL}

    @app.get("/api/ui/analyses/{run_id}/stream")
    async def stream(run_id: str, request: Request, after: int = 0):
        store.get(run_id)
        hdr = request.headers.get("last-event-id")
        cursor = max(after, int(hdr)) if hdr and hdr.isdigit() else after

        async def gen():
            nonlocal cursor
            idle = 0
            while True:
                if await request.is_disconnected():
                    return
                status = store.get(run_id)["overall_status"]               # read status FIRST: terminal events are appended before the flip
                evs = store.events(run_id, cursor, 500)
                for ev in evs:
                    cursor = ev["seq"]
                    yield f"id: {ev['seq']}\nevent: {ev['kind']}\ndata: {json.dumps(ev, separators=(',', ':'))}\n\n"
                if not evs and status in TERMINAL:
                    yield "event: end\ndata: {}\n\n"
                    return
                idle = 0 if evs else idle + 1
                if idle and idle % 30 == 0:
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.3)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/ui/analyses/{run_id}/cancel")
    async def cancel(run_id: str):
        return runner.cancel(run_id)

    @app.get("/api/ui/runner")
    async def runner_state():
        return runner.state()

    return app


app = create_app()
