"""One-job-at-a-time runner (fixed ports and the DemoShop cart race forbid concurrency). Visible FIFO queue, cooperative cancel.

Phase 2 executes the ingestion stages for real (HAR -> workflow -> value graph). Later stages are NOT executed here: they stay `not_started`
(or `deferred`/`blocked`) and the run's `scope` says `ingestion_only`. The runner itself starts no subprocess; the replay stage starts (and always stops, in a finally) one local DemoShop process through the engine's environment helper, and only if port 8001 is free. Cancel is cooperative: it flags the run and the runner stops at the next step boundary. Nothing here kills a process by name or id."""
from __future__ import annotations

import collections
import concurrent.futures
import json
import threading
import traceback
from pathlib import Path
from typing import Optional

from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.runs import RunError, RunStore

BLOCKED_AT_CREATION = {
    "repair": ("deferred", "Deferred: no model access or billing yet. No model has been called."),
    "sandbox": ("blocked", "Blocked: needs a candidate patch, and repair is deferred."),
    "github_pr": ("blocked", "Blocked: needs a validated repair. Dry-run adapter only."),
    "ci": ("blocked", "Blocked: needs a pull request. The workflow has never run on GitHub."),
}


def scrub(msg: str) -> str:
    return str(msg).replace(str(ROOT), "<repo>").replace(str(ROOT).replace("\\", "/"), "<repo>")[:400]


def ingest_stages(store: RunStore, run_id: str, har: dict, flow_mode: str, cancelled) -> None:
    """Real engine calls. Imported lazily so that importing the API never loads the engine."""
    from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
    from replaysmith.engine.rebinding.models.dependency import DependencyClassification

    rdir = store._dir(run_id)
    (rdir / "har_redacted.json").write_text(json.dumps(har), encoding="utf-8")
    art = WorkflowArtifactStore(base_dir=rdir / "engine_store")

    store.set_stage(run_id, "har_ingestion", "running", note="parsing the redacted HAR with the engine's ingestion service")
    res = WorkflowIngestionService(store=art).ingest_har(json.dumps(har), name=run_id, persist=True)
    if not res.is_successful:
        raise RuntimeError("ingestion failed: " + "; ".join(str(e) for e in (res.errors or []))[:300])
    wid = res.workflow_id
    store.set_stage(run_id, "har_ingestion", "completed", summary={"workflow_id": wid, "entries": len(har["log"]["entries"])}, artifacts=["engine_store"])
    if cancelled():
        return

    store.set_stage(run_id, "dependency_inference", "running", note=f"value-flow mode {flow_mode}")
    _, template = WorkflowValueAnalyzer(artifact_store=art, flow_mode=flow_mode).analyze_by_id(wid, persist=True)
    graph = art.load_value_graph(wid)
    deps = list(graph.dependencies)
    cred = sum(d.classification == DependencyClassification.PROTECTED_CREDENTIAL for d in deps)
    confirmed = sum(bool(d.is_confirmed) and d.classification != DependencyClassification.PROTECTED_CREDENTIAL for d in deps)
    ambiguous = sum(not d.is_confirmed for d in deps)
    n = len(template.interactions)
    store.set_stage(run_id, "workflow", "completed", summary={"interactions": n, "workflow_id": wid})
    store.append_event(run_id, "workflow_ingested", "workflow", {"interactions": n, "workflow_id": wid})
    dep_summary = {"flow_mode": flow_mode, "edges_total": len(deps), "confirmed_data_edges": confirmed, "credential_edges": cred, "unconfirmed_or_ambiguous": ambiguous}
    store.set_stage(run_id, "dependency_inference", "experimental" if flow_mode == "v2" else "completed", summary=dep_summary,
                    note="Value-flow v2 is experimental; its graph cannot be used for regression-test synthesis." if flow_mode == "v2" else "")
    store.append_event(run_id, "dependencies_inferred", "dependency_inference", dep_summary)


class Runner:
    def __init__(self, store: RunStore) -> None:
        self.store = store
        self._q: collections.deque[str] = collections.deque()
        self._cv = threading.Condition()
        self._current: Optional[str] = None
        self._cancel: set[str] = set()
        self._thread: Optional[threading.Thread] = None

    def state(self) -> dict:
        with self._cv:
            return {"busy": self._current is not None, "current": self._current, "queue": list(self._q)}

    def _positions(self) -> None:
        for i, rid in enumerate(self._q):
            try:
                self.store.update(rid, queue_position=i + 1)
            except RunError:
                pass

    def submit(self, run_id: str) -> dict:
        with self._cv:
            run = self.store.get(run_id)
            if run["mode"] != "live" or run["overall_status"] != "created":
                raise RunError("only a freshly created live run can be started")
            self._q.append(run_id)
            self.store.update(run_id, overall_status="queued")
            self.store.append_event(run_id, "run_queued", None, {"position": len(self._q)})
            self._positions()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, name="rs-runner", daemon=True)
                self._thread.start()
            self._cv.notify_all()
        return self.store.get(run_id)

    def cancel(self, run_id: str) -> dict:
        with self._cv:
            if run_id in self._q:
                self._q.remove(run_id)
                self.store.append_event(run_id, "run_cancelled", None, {"while": "queued"})
                self.store.update(run_id, overall_status="cancelled", queue_position=None)
                self._positions()
            elif self._current == run_id:
                self._cancel.add(run_id)               # cooperative: honoured at the next step boundary
            else:
                raise RunError("run is neither queued nor running")
        return self.store.get(run_id)

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._q:
                    if not self._cv.wait(timeout=30):
                        self._thread = None
                        return
                rid = self._q.popleft()
                self._current = rid
                self._positions()
            try:
                self._execute(rid)
            finally:
                with self._cv:
                    self._current = None
                    self._cancel.discard(rid)

    def _execute(self, rid: str) -> None:
        st = self.store
        run = st.get(rid)
        st.update(rid, overall_status="running", queue_position=None)
        st.append_event(rid, "run_started", None, {"scope": run["scope"]})
        cfg = run["inputs"].get("config", {})
        try:
            har = st.load_upload(run["inputs"]["har"]["upload_id"])["har"]
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                fut = ex.submit(ingest_stages, st, rid, har, cfg.get("flow_mode", "v1"), lambda: rid in self._cancel)
                try:
                    fut.result(timeout=int(cfg.get("timeout_seconds", 300)))
                except concurrent.futures.TimeoutError:
                    raise RuntimeError(f"timed out after {cfg.get('timeout_seconds', 300)} s")
            if rid not in self._cancel and cfg.get("run_replay", True) and run["inputs"].get("target") == "demoshop":
                from replaysmith.workspace_api import replay_job
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                    fut = ex.submit(replay_job.run_replays, st, rid, lambda: rid in self._cancel)
                    try:
                        fut.result(timeout=int(cfg.get("timeout_seconds", 300)))
                    except concurrent.futures.TimeoutError:
                        raise RuntimeError("replay timed out")
            elif run["inputs"].get("target") == "taskboard":
                st.set_stage(rid, "replay", "unavailable", note="Replay of TaskBoard workflows is not wired into the UI runner yet; the engine supports it.")
            if rid in self._cancel:
                st.append_event(rid, "run_cancelled", None, {"while": "running"})
                st.update(rid, overall_status="cancelled")
                return
            st.append_event(rid, "run_completed", None, {"scope": run["scope"], "note": "Ingestion and replay ran. Later stages are not executed by this build."})
            st.update(rid, overall_status="completed")       # status flips AFTER the terminal event so a streaming reader can never miss it
        except Exception as e:                                               # noqa: BLE001
            cur = st.get(rid)["current_stage"] or "har_ingestion"
            msg = scrub(f"{type(e).__name__}: {e}")
            try:
                st.set_stage(rid, cur, "failed", note=msg)
            except RunError:
                pass
            st.append_event(rid, "run_failed", cur, {"error": msg})
            st.update(rid, overall_status="failed", error={"message": msg, "stage": cur})
            traceback.print_exc()
