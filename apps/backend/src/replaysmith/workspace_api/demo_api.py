"""Demo runner API (loopback only), mounted under /api/ui/demo by the workspace API.

It starts, stops, resumes and reads runs of ``python -m replaysmith.demo.e2e`` as subprocesses and serves what those runs wrote. It never reads the model key (the runner subprocess
does, and only for a paid run), never opens a path it was not given by a fixed table, and refuses a paid run without the owner's typed ``approve`` AND every runner guard.

Sources shown for a stage come from the run's own events.jsonl, never guessed. A stored replay is a run too, but every stage of it is labelled STORED RESULT (or FIXTURE for recorded
inputs, MOCK for a scripted mock result), never LIVE RUN."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from replaysmith.demo import bundle as B
from replaysmith.demo.events import scrub
from replaysmith.demo.scenarios import SCENARIOS
from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.fsretry import FileLocked, read_text

DEMO_DIR = ROOT / "storage" / "demo" / "ui"
ID_RX = re.compile(r"^[a-z0-9]{6,20}$")
MODES = ("stored", "live_replay", "mock", "real")
FALLBACK_CODES = {2, 3, 4}                      # usage, stage failure, leak abort: a live step failed. 5 (not accepted) and 6 (cap hit) are real outcomes and never fall back
CONFIRM_WORD = "approve"
ARTIFACTS = ("evidence", "analysis", "regression_test", "validation", "patch", "pr_body")
CODE = {"stored": "s", "live_replay": "l", "mock": "m", "real": "r"}

# the eleven runner stages plus the CI row; ``ui`` is the existing workspace stage the step belongs to (None where the UI has no stage of its own)
DEMO_STAGES = [
    {"id": "setup", "label": "Scenario setup", "ui": None, "what": "Builds a clean copy of the reference app with the defect injected; checks it carries no bug gate or annotation."},
    {"id": "har", "label": "HAR load and redact", "ui": "har_ingestion", "what": "Loads the recorded session and redacts secret values."},
    {"id": "detect", "label": "Failure detection", "ui": "replay", "what": "Finds the failing request (HTTP status >= 400 only)."},
    {"id": "replay", "label": "Replay confirmation", "ui": "replay", "what": "Replays the recording on the buggy and on the clean application."},
    {"id": "minimize", "label": "Minimization (ReplayDD v1)", "ui": "minimization", "what": "Shrinks the recording to the interactions the failure needs."},
    {"id": "analysis", "label": "Necessity, regression test, localization", "ui": "necessity", "what": "Labels steps, synthesizes the regression test, ranks suspect lines."},
    {"id": "evidence", "label": "ReplaySmith evidence package", "ui": None, "what": "Builds the text the repair agent receives and leak-scans it."},
    {"id": "repair", "label": "Repair agent", "ui": "repair", "what": "Aider through the budget proxy (one request, no retries)."},
    {"id": "validate", "label": "Independent validation", "ui": "sandbox", "what": "Seven stages in Docker; the independent suite runs evaluator-side."},
    {"id": "pr_package", "label": "PR package (dry run)", "ui": "github_pr", "what": "Branch name, two-commit plan and PR body. Nothing is pushed."},
    {"id": "final", "label": "Human approval gate", "ui": None, "what": "AWAITING_HUMAN_APPROVAL. ReplaySmith never merges."},
]
CI_ROW = {"id": "ci", "label": "CI verification", "ui": "ci", "source": "deferred", "status": "deferred",
          "what": "Not run on GitHub: the sandbox repository is not wired to the larger demo application yet (see docs/DEMO_PR_SANDBOX_PLAN.md)."}
STOP_NOTE = "stopped by the presenter"
# estimates come from measured runs only: pilot-1 attempts (accepted) and the first real demo run of each scenario, all locally computed, not Google-verified
ESTIMATES = {"hb002": "INR 0.6 to 1.3 (pilot-1 accepted attempts 0.61 to 0.93; first real demo run 0.83)",
             "hb004": "INR 1.3 to 3.0 (pilot-1 accepted attempts 1.31 and 1.52; first real demo run 2.87, which used 6,175 output tokens)"}


class RunReq(BaseModel):
    scenario: Literal["hb002", "hb004"]
    mode: Literal["stored", "live_replay", "mock", "real"] = "stored"
    confirm: Optional[str] = Field(None, max_length=20)


class DemoJobs:
    """One job at a time. Only processes started here are ever signalled."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: Optional[subprocess.Popen] = None
        self.run_id: Optional[str] = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run_py(args: list, timeout: int, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    import os
    env = {**os.environ, "PYTHONPATH": str(ROOT / "apps" / "backend" / "src"), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-m", "replaysmith.demo.e2e", *args], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout)


def display_scan(text: str, tolerate: tuple = ()) -> Optional[str]:
    """None when the text may be shown. Key and host-path patterns, benchmark markers and held-out symbols are refused. Lines of the repair agent's own PATCH that coincide with the reference fix are
    NOT refused: a correct patch may legitimately equal it, it is the model's output, and it is shown on the loopback interface only and never exported."""
    from replaysmith.demo.events import scrub as _scrub
    from replaysmith.demo.bundle import _PATH_LEAK
    from replaysmith.engine.repair.spec_builder_v5 import scan_leaks_v5
    if _scrub(text) != text or _PATH_LEAK.search(text):
        return "contains a key-like string or an absolute user path"
    leaks = [x for x in scan_leaks_v5(text, ROOT) if "ground-truth files" not in x and not any(t in x for t in tolerate)]
    return "; ".join(leaks[:2]) if leaks else None


def build_router(demo_dir: Optional[Path] = None) -> APIRouter:
    base = Path(demo_dir or DEMO_DIR)
    base.mkdir(parents=True, exist_ok=True)
    jobs = DemoJobs()
    router = APIRouter(prefix="/api/ui/demo")
    router.state = type("S", (), {"base": base, "jobs": jobs})()                       # type: ignore[attr-defined]

    def run_dir(run_id: str) -> Path:
        if not ID_RX.match(run_id):
            raise HTTPException(404, "unknown run")
        d = (base / run_id)
        if not d.is_dir() or d.resolve().parent != base.resolve():
            raise HTTPException(404, "unknown run")
        return d

    def meta(d: Path) -> dict:
        p = d / "ui_run.json"
        return json.loads(read_text(p)) if p.is_file() else {}

    def save_meta(d: Path, m: dict) -> None:
        tmp = d / "ui_run.tmp"
        tmp.write_text(json.dumps(m, indent=1), encoding="utf-8")
        tmp.replace(d / "ui_run.json")

    def manifest(d: Path) -> Optional[dict]:
        p = d / "manifest.json"
        try:
            return json.loads(read_text(p)) if p.is_file() else None
        except FileLocked:
            raise                                                                    # a locked manifest is never reported as "no manifest"
        except (OSError, ValueError):
            return None

    def events(d: Path, after: int) -> list:
        p = d / "events.jsonl"
        out = []
        if p.is_file():
            for ln in read_text(p).splitlines():
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue                                                           # a torn last line is ignored
                if e.get("seq", 0) > after:
                    out.append(e)
        return out

    def alive(run_id: str) -> bool:
        return jobs.proc is not None and jobs.run_id == run_id and jobs.proc.poll() is None

    def new_id(scenario: str, mode: str) -> str:
        stamp = datetime.now().strftime("%y%m%d%H%M%S")
        rid = f"{scenario}{CODE[mode]}{stamp}"
        n = 0
        while (base / rid).exists():                                                 # two runs in the same second get distinct directories
            n += 1
            rid = f"{scenario}{CODE[mode]}{stamp[:-1]}{n}"[:20]
        return rid

    def start_stored(scenario: str, requested: str, reason: Optional[str] = None) -> str:
        rid = new_id(scenario, "stored")
        d = base / rid
        r = _run_py(["run", "--scenario", scenario, "--repair", "stored", "--offline", "--out", str(d)], 120)
        if r.returncode != 0 or not (d / "manifest.json").is_file():
            raise HTTPException(409, "no stored run is available for this scenario (golden bundle missing or unreadable)")
        save_meta(d, {"mode": "stored", "requested_mode": requested, "scenario": scenario, "started_at": _now(), "fallback_reason": reason})
        return rid

    def spawn(scenario: str, mode: str, approved: bool) -> str:
        rid = new_id(scenario, mode)
        d = base / rid
        d.mkdir(parents=True)
        args = ["run", "--scenario", scenario, "--out", str(d)]
        args += {"live_replay": ["--repair", "stored"], "mock": ["--repair", "mock"], "real": ["--repair", "real", "--i-have-approval"]}[mode]
        if mode in ("mock", "real"):
            args += ["--validation-mode", "docker"]
        import os
        env = {**os.environ, "PYTHONPATH": str(ROOT / "apps" / "backend" / "src"), "PYTHONUTF8": "1"}
        log = open(d / "runner.log", "ab")
        jobs.proc = subprocess.Popen([sys.executable, "-m", "replaysmith.demo.e2e", *args], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        jobs.run_id = rid
        save_meta(d, {"mode": mode, "requested_mode": mode, "scenario": scenario, "started_at": _now(), "pid": jobs.proc.pid, "fallback_reason": None, "approved_by_typed_confirmation": approved})
        return rid

    def failure_reason(d: Path) -> str:
        mf = manifest(d) or {}
        for n, s in (mf.get("stages") or {}).items():
            if s.get("status") == "failed":
                return scrub(f"{n}: {str(s.get('error'))[:160]}")
        try:
            tail = (d / "runner.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
            return scrub(tail[0][:160]) if tail else "the runner exited before writing any stage"
        except OSError:
            return "the runner exited before writing any stage"

    def refresh(run_id: str, d: Path) -> dict:
        """Settle a finished job: record its exit code, and fall back to a STORED run, visibly, when a live step failed. Idempotent."""
        m = meta(d)
        if not (jobs.proc is not None and jobs.run_id == run_id and jobs.proc.poll() is not None and "exit_code" not in m):
            return m
        # Settling writes the run's metadata, as start, stop and resume do under jobs.lock. Take the lock without waiting: if one of them holds it, leave the run unsettled and
        # let the next poll do it, so a poll can never overwrite what a resume has just written.
        if not jobs.lock.acquire(blocking=False):
            return m
        try:
            m = meta(d)
            if not (jobs.proc is not None and jobs.run_id == run_id and jobs.proc.poll() is not None and "exit_code" not in m):
                return m
            m["exit_code"] = jobs.proc.returncode
            m["finished_at"] = _now()
            if m.get("stopped_by_user"):
                m["outcome"] = "stopped"
            elif m["exit_code"] in FALLBACK_CODES or (m["exit_code"] not in (0, 5, 6)):
                reason = failure_reason(d)
                try:
                    m["fallback_run_id"] = start_stored(m["scenario"], m["requested_mode"], reason)
                    m["fallback_reason"] = reason
                except HTTPException:
                    m["fallback_reason"] = reason + " (and no stored run is available)"
                m["outcome"] = "failed_live"
            else:
                m["outcome"] = {0: "completed", 5: "not_accepted", 6: "cap_hit"}[m["exit_code"]]
            save_meta(d, m)
            return m
        finally:
            jobs.lock.release()

    # ------------------------------------------------------------------------------------------------------------------------ reads
    @router.get("/scenarios")
    async def scenarios():
        out = []
        for sid, sc in SCENARIOS.items():
            try:
                b = B.load(ROOT, sid)
                bun = {"origin": b["origin"], "sha256_short": b["bundle_sha256"][:12], "created_at": b["created_at"], "model": b["repair"].get("model"),
                       "cost_inr": b["repair"].get("cost_inr"), "category": b["repair"].get("category"), "label": "STORED RESULT" if b["origin"] == "real" else "MOCK"}
            except B.BundleError:
                bun = None
            out.append({"id": sid, "bug": sc.bug, "title": sc.ticket_title, "note": sc.note, "estimate_inr": ESTIMATES[sid], "bundle": bun})
        return {"scenarios": out, "modes": [
            {"id": "stored", "label": "Stored run", "paid": False, "offline": True, "what": "Replays recorded results from files. No app, Docker or model. Always works."},
            {"id": "live_replay", "label": "Live replay + stored repair", "paid": False, "offline": False, "what": "Rebuilds the workspace and replays the failure now; the repair is replayed from the stored bundle."},
            {"id": "mock", "label": "Mock rehearsal", "paid": False, "offline": False, "what": "Runs the repair path against the scripted local mock upstream. Plumbing only: not a model repair."},
            {"id": "real", "label": "Live real repair (paid)", "paid": True, "offline": False, "what": "One real model request through the budget proxy, then Docker validation."}],
            "confirm_word": CONFIRM_WORD, "supported_targets": "DemoShop, TaskBoard and demo-shop-l only"}

    # Plain `def` handlers on purpose: FastAPI runs them in its thread pool. They start subprocesses (the runner, the PID-bound stop) and wait for them; as `async def` they stalled every other API call for seconds.
    @router.get("/preflight")
    def preflight():
        try:
            r = _run_py(["preflight"], 45)
            if r.returncode != 0:
                return {"ok": False, "error": scrub(r.stderr.strip().splitlines()[-1][:200] if r.stderr.strip() else "preflight failed")}
            return {"ok": True, **json.loads(r.stdout)}
        except (subprocess.TimeoutExpired, ValueError) as e:
            return {"ok": False, "error": f"preflight did not complete ({type(e).__name__})"}

    @router.get("/runs")
    async def list_runs():
        rows = []
        for d in sorted((p for p in base.iterdir() if p.is_dir() and ID_RX.match(p.name)), key=lambda p: p.stat().st_mtime, reverse=True)[:30]:
            m, mf = meta(d), manifest(d) or {}
            rows.append({"id": d.name, "scenario": m.get("scenario") or mf.get("scenario"), "mode": m.get("mode"), "final_state": mf.get("final_state"), "running": alive(d.name),
                         "started_at": m.get("started_at")})
        return {"runs": rows, "busy": jobs.proc is not None and jobs.proc.poll() is None}

    @router.get("/runs/{run_id}")
    async def get_run(run_id: str, after: int = 0):
        d = run_dir(run_id)
        m = refresh(run_id, d)
        mf = manifest(d)
        evs = events(d, max(0, after))
        done = {e["demo_stage"]: e for e in events(d, 0) if e.get("kind") == "stage_completed"}
        failed = {e["demo_stage"]: e for e in events(d, 0) if e.get("kind") == "stage_failed"}
        started = {e["demo_stage"]: e for e in events(d, 0) if e.get("kind") == "stage_started"}
        stages = []
        for s in DEMO_STAGES:
            ms = ((mf or {}).get("stages") or {}).get(s["id"], {})
            if s["id"] in done:
                st, src = "completed", done[s["id"]]["source"]
            elif s["id"] in failed:
                st, src = "failed", "live"
            elif s["id"] in started:
                st, src = "running", "live"
            else:
                st, src = "not_started", "none"
            stages.append({**s, "status": st, "source": src, "seconds": ms.get("seconds"), "started_at": ms.get("started_at") or (started.get(s["id"]) or {}).get("ts"),
                           "finished_at": ms.get("finished_at"), "summary": (done.get(s["id"]) or {}).get("payload", {}).get("summary"), "error": ms.get("error")})
        running = alive(run_id)
        final = (mf or {}).get("final_state")
        status = "running" if running else (m.get("outcome") or ("completed" if final else "not_started"))
        return {"id": run_id, "scenario": m.get("scenario") or (mf or {}).get("scenario"), "mode": m.get("mode"), "requested_mode": m.get("requested_mode"), "status": status,
                "running": running, "final_state": final, "stages": stages + [CI_ROW], "events": evs, "last_seq": evs[-1]["seq"] if evs else after,
                "fallback_run_id": m.get("fallback_run_id"), "fallback_reason": m.get("fallback_reason"), "repair": (mf or {}).get("repair"), "offline": bool((mf or {}).get("offline")),
                "started_at": m.get("started_at"), "exit_code": m.get("exit_code"), "banner": banner(m, mf)}

    def banner(m: dict, mf: Optional[dict]) -> Optional[dict]:
        if m.get("mode") == "stored" and m.get("fallback_reason"):
            return {"tone": "warn", "text": f"STORED RESULT (live failed: {m['fallback_reason']})"}
        if m.get("fallback_run_id"):
            return {"tone": "warn", "text": f"Live run failed: {m.get('fallback_reason')}. A STORED RESULT run was opened instead.", "open": m["fallback_run_id"]}
        if m.get("outcome") == "cap_hit":
            return {"tone": "err", "text": "CAP_HIT: the model used its whole output budget. Not retried and not exported."}
        if m.get("outcome") == "not_accepted":
            return {"tone": "err", "text": "NOT ACCEPTED by independent validation. Not retried and not exported."}
        return None

    # --------------------------------------------------------------------------------------------------------------------- artifacts
    @router.get("/runs/{run_id}/artifact/{name}")
    async def artifact(run_id: str, name: str):
        d = run_dir(run_id)
        if name not in ARTIFACTS:
            raise HTTPException(404, "unknown artifact")
        mf = manifest(d) or {}
        text, source, kind, note = None, "none", "text", ""
        done = {e["demo_stage"]: e for e in events(d, 0) if e.get("kind") == "stage_completed"}

        def src(stage: str) -> str:
            return (done.get(stage) or {}).get("source", "none")
        if name == "evidence":
            p = d / "evidence" / "C1_replaysmith_evidence.txt"
            text, source = (read_text(p) if p.is_file() else None), src("evidence")
        elif name == "regression_test":
            p = d / "regression_test.py"
            text, source, kind = (read_text(p) if p.is_file() else None), src("analysis"), "code"
        elif name in ("analysis", "validation"):
            files = {"analysis": ["analysis", "minimize", "replay"], "validation": ["validate"]}[name]
            obj = {}
            for f in files:
                p = d / "state" / f"{f}.json"
                if p.is_file():
                    obj[f] = json.loads(read_text(p))
            text, source, kind = (json.dumps(obj, indent=1) if obj else None), src("analysis" if name == "analysis" else "validate"), "json"
        elif name == "pr_body":
            p = d / "pr" / "PR_BODY.md"
            text, source, kind = (read_text(p) if p.is_file() else None), src("pr_package"), "markdown"
        elif name == "patch":
            kind = "diff"
            rep = json.loads(read_text(d / "state" / "repair.json")) if (d / "state" / "repair.json").is_file() else {}
            source = src("repair")
            if rep.get("origin") == "mock":
                note = "A MOCK run carries no diff: the scripted patch is evaluator-side material."
            elif mf.get("repair") == "stored" and rep.get("origin") == "real":
                text = B.private_diff(ROOT, mf["scenario"])
                note = "The model's own patch from the private local sidecar (never part of a snapshot, bundle or export)."
            elif (d / "evaluator" / "patch.diff").is_file():
                text, note = read_text(d / "evaluator" / "patch.diff"), "The model's own patch from this run (local only)."
        withheld = None
        if text is not None:
            # the synthesizer's generic docstring says "buggy variant"; that word is not benchmark content, so only that marker is tolerated, and only for the generated test
            withheld = display_scan(text, ("'BUGGY VARIANT'",) if name == "regression_test" else ())
            if withheld:
                text = None
        return {"name": name, "kind": kind, "source": source, "text": text, "withheld": withheld, "note": note, "local_only": name == "patch",
                "available": text is not None}

    # --------------------------------------------------------------------------------------------------------------------- control
    @router.post("/runs", status_code=201)
    def start(body: RunReq):
        with jobs.lock:
            if jobs.proc is not None and jobs.proc.poll() is None:
                raise HTTPException(409, "a run is already in progress; stop it or wait (jobs are sequential)")
            if body.mode == "stored":
                return {"id": start_stored(body.scenario, "stored"), "mode": "stored"}
            if body.mode == "real":
                if (body.confirm or "").strip().lower() != CONFIRM_WORD:
                    raise HTTPException(400, f"A paid run needs your typed confirmation: type '{CONFIRM_WORD}' in the confirmation box.")
                pf = preflight()
                if not pf.get("ok") or not pf.get("ready_for_real"):
                    reasons = pf.get("blocking_reasons") or [pf.get("error") or "preflight failed"]
                    fb = None
                    try:
                        fb = start_stored(body.scenario, "real", "preflight refused: " + "; ".join(reasons)[:160])
                    except HTTPException:
                        pass
                    raise HTTPException(409, {"refused": True, "reasons": reasons, "fallback_run_id": fb})
            elif body.mode == "live_replay":
                pf = preflight()
                if not pf.get("ok") or not pf.get("docker_up"):
                    reason = "preflight: " + ("Docker is not running" if pf.get("ok") else str(pf.get("error")))
                    raise HTTPException(409, {"refused": True, "reasons": [reason], "fallback_run_id": start_stored(body.scenario, "live_replay", reason)})
            rid = spawn(body.scenario, body.mode, body.mode == "real")
            return {"id": rid, "mode": body.mode}

    @router.post("/runs/{run_id}/stop")
    def stop(run_id: str):
        d = run_dir(run_id)
        with jobs.lock:
            if not alive(run_id):
                return {"stopped": False, "reason": "no job of this runner is running for that id"}
            m = meta(d)
            m["stopped_by_user"] = True
            save_meta(d, m)
            pid = jobs.proc.pid                                                      # type: ignore[union-attr]
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)    # our own process and the children it started, nothing else
            try:
                jobs.proc.wait(timeout=15)                                           # type: ignore[union-attr]
            except subprocess.TimeoutExpired:
                pass
        EventLogAppend(d, "log", {"message": STOP_NOTE})
        return {"stopped": True}

    @router.post("/runs/{run_id}/resume")
    def resume(run_id: str, body: Optional[RunReq] = None):
        d = run_dir(run_id)
        with jobs.lock:
            if jobs.proc is not None and jobs.proc.poll() is None:
                raise HTTPException(409, "a run is already in progress")
            m = meta(d)
            mf = manifest(d)
            if not mf or m.get("mode") in (None, "stored"):
                raise HTTPException(400, "only an interrupted live, mock or real run can be resumed (a stored run is replayed again instead)")
            if mf.get("final_state"):
                raise HTTPException(400, "this run already finished")
            args = ["resume", "--out", str(d)]
            if m.get("mode") == "real":
                if not body or (body.confirm or "").strip().lower() != CONFIRM_WORD:
                    raise HTTPException(400, f"Resuming a paid run needs your typed confirmation: type '{CONFIRM_WORD}'.")
                args.append("--i-have-approval")
            import os
            env = {**os.environ, "PYTHONPATH": str(ROOT / "apps" / "backend" / "src"), "PYTHONUTF8": "1"}
            log = open(d / "runner.log", "ab")
            jobs.proc = subprocess.Popen([sys.executable, "-m", "replaysmith.demo.e2e", *args], cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            jobs.run_id = run_id
            m.pop("exit_code", None)
            m.pop("stopped_by_user", None)
            m.pop("outcome", None)
            m["pid"] = jobs.proc.pid
            save_meta(d, m)
        return {"id": run_id, "resumed": True}

    return router


def EventLogAppend(d: Path, kind: str, payload: dict) -> None:
    from replaysmith.demo.events import EventLog
    mf = json.loads(read_text(d / "manifest.json")) if (d / "manifest.json").is_file() else None
    if mf:
        EventLog(d, mf["run_id"]).emit(kind, None, payload, "live")
