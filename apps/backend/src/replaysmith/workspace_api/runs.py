"""Durable analysis runs: one folder per run, `run.json` (atomic replace) plus an append-only `events.jsonl` with a monotonic `seq`.

The event log is the source of truth for the UI (live updates, refresh, history). It does not replace the engine's artifact store; a run only
references engine artifacts. Nothing here executes engine code."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from replaysmith.workspace_api.stages import STAGE_IDS, STAGE_STATUSES, SOURCES

RUN_ID_RE = re.compile(r"^(RS-\d{4,6}|ST-[A-Z0-9-]{3,20})$")
UPLOAD_ID_RE = re.compile(r"^[0-9a-f]{16}$")
TERMINAL = {"completed", "failed", "cancelled", "not_analysable"}
OVERALL = ("created", "queued", "running", "completed", "failed", "cancelled", "not_analysable")
EVENT_KINDS = {"run_created", "run_queued", "run_started", "stage_started", "stage_completed", "stage_failed", "stage_status", "har_validated",
               "workflow_ingested", "dependencies_inferred", "stored_import", "replay_started", "replay_step", "replay_finished", "log", "run_completed", "run_failed", "run_cancelled"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class RunError(Exception):
    pass


class RunStore:
    def __init__(self, base: Path) -> None:
        self.base = Path(base)
        self.base.mkdir(parents=True, exist_ok=True)
        (self.base / "_uploads").mkdir(exist_ok=True)
        self._lock = threading.RLock()
        self._seq: dict[str, int] = {}

    # ---- paths
    def _dir(self, run_id: str) -> Path:
        if not RUN_ID_RE.match(run_id or ""):
            raise RunError("invalid run id")
        return self.base / run_id

    def _write_json(self, path: Path, obj: Any) -> None:
        tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.{threading.get_ident()}.tmp")           # unique per writer, so two threads never share a temp file
        tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
        for attempt in range(40):                                                                      # Windows refuses the rename while a reader (or a scanner) holds the target open
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 39:
                    tmp.unlink(missing_ok=True)
                    raise
                time.sleep(0.025)

    # ---- uploads (already redacted HAR + its validation report)
    def save_upload(self, upload_id: str, redacted_har: dict, report: dict) -> None:
        if not UPLOAD_ID_RE.match(upload_id):
            raise RunError("invalid upload id")
        with self._lock:
            self._write_json(self.base / "_uploads" / f"{upload_id}.json", {"report": report, "har": redacted_har})

    def load_upload(self, upload_id: str) -> dict:
        if not UPLOAD_ID_RE.match(upload_id or ""):
            raise RunError("invalid upload id")
        p = self.base / "_uploads" / f"{upload_id}.json"
        if not p.is_file():
            raise RunError("unknown upload (validate the HAR again)")
        return json.loads(p.read_text(encoding="utf-8"))

    # ---- runs
    def _next_id(self) -> str:
        n = 0
        for p in self.base.iterdir():
            m = re.match(r"^RS-(\d{4,6})$", p.name)
            if m:
                n = max(n, int(m.group(1)))
        return f"RS-{n + 1:04d}"

    def create(self, *, inputs: dict, scope: str, mode: str, run_id: Optional[str] = None, initial_stages: Optional[dict] = None) -> dict:
        with self._lock:
            rid = run_id or self._next_id()
            d = self._dir(rid)
            if d.exists():
                raise RunError("run already exists")
            d.mkdir(parents=True)
            stages = {s: {"status": "not_started", "source": "none", "started_at": None, "finished_at": None, "summary": {}, "note": "", "artifacts": []} for s in STAGE_IDS}
            for k, v in (initial_stages or {}).items():
                stages[k].update(v)
            run = {"id": rid, "created_at": now(), "updated_at": now(), "mode": mode, "scope": scope, "overall_status": "created", "current_stage": None,
                   "inputs": inputs, "stages": stages, "queue_position": None, "error": None}
            self._write_json(d / "run.json", run)
            (d / "events.jsonl").touch()
            self._seq[rid] = 0
            self.append_event(rid, "run_created", None, {"mode": mode, "scope": scope}, "live" if mode == "live" else "stored")
            return self.get(rid)

    def get(self, run_id: str) -> dict:
        p = self._dir(run_id) / "run.json"
        if not p.is_file():
            raise RunError("unknown run")
        return json.loads(p.read_text(encoding="utf-8"))

    def exists(self, run_id: str) -> bool:
        try:
            return (self._dir(run_id) / "run.json").is_file()
        except RunError:
            return False

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.base.iterdir(), reverse=True):
            if RUN_ID_RE.match(p.name) and (p / "run.json").is_file():
                try:
                    out.append(json.loads((p / "run.json").read_text(encoding="utf-8")))
                except ValueError:
                    continue
        out.sort(key=lambda r: r["created_at"], reverse=True)
        return out

    def update(self, run_id: str, **fields: Any) -> dict:
        with self._lock:
            run = self.get(run_id)
            for k, v in fields.items():
                if k == "overall_status" and v not in OVERALL:
                    raise RunError("bad overall status")
                run[k] = v
            run["updated_at"] = now()
            self._write_json(self._dir(run_id) / "run.json", run)
            return run

    def set_stage(self, run_id: str, stage: str, status: str, *, source: str = "live", summary: Optional[dict] = None, note: str = "",
                  artifacts: Optional[list] = None, emit: bool = True) -> dict:
        if stage not in STAGE_IDS or status not in STAGE_STATUSES or source not in SOURCES:
            raise RunError("bad stage, status or source")
        with self._lock:
            run = self.get(run_id)
            st = run["stages"][stage]
            if status == "running" and not st.get("started_at"):
                st["started_at"] = now()
            if status in ("completed", "failed", "cancelled"):
                st["finished_at"] = now()
            st.update(status=status, source=source)
            if summary is not None:
                st["summary"] = summary
            if note:
                st["note"] = note
            if artifacts is not None:
                st["artifacts"] = artifacts
            run["stages"][stage] = st
            if status == "running":
                run["current_stage"] = stage
            run["updated_at"] = now()
            self._write_json(self._dir(run_id) / "run.json", run)
        if emit:
            kind = {"running": "stage_started", "completed": "stage_completed", "failed": "stage_failed"}.get(status, "stage_status")
            self.append_event(run_id, kind, stage, {"status": status, "summary": summary or {}, "note": note}, source)
        return self.get(run_id)

    # ---- events
    def _load_seq(self, run_id: str) -> int:
        if run_id in self._seq:
            return self._seq[run_id]
        last = 0
        p = self._dir(run_id) / "events.jsonl"
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        last = max(last, int(json.loads(line)["seq"]))
                    except (ValueError, KeyError):
                        continue
        self._seq[run_id] = last
        return last

    def append_event(self, run_id: str, kind: str, stage: Optional[str], payload: dict, source: str = "live") -> dict:
        if kind not in EVENT_KINDS or source not in SOURCES or (stage is not None and stage not in STAGE_IDS):
            raise RunError("bad event kind, stage or source")
        with self._lock:
            seq = self._load_seq(run_id) + 1
            ev = {"run_id": run_id, "seq": seq, "ts": now(), "stage": stage, "kind": kind, "source": source, "payload": payload}
            with open(self._dir(run_id) / "events.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, separators=(",", ":")) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._seq[run_id] = seq
            return ev

    def events(self, run_id: str, after: int = 0, limit: int = 1000) -> list[dict]:
        p = self._dir(run_id) / "events.jsonl"
        if not p.is_file():
            raise RunError("unknown run")
        out: list[dict] = []
        with self._lock:
            text = p.read_text(encoding="utf-8")
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue                      # a torn last line is ignored, never fabricated
            if ev["seq"] > after:
                out.append(ev)
                if len(out) >= limit:
                    break
        return out

    # ---- statistics (computed from persisted runs only)
    def stats(self) -> dict:
        runs = self.list()
        live = [r for r in runs if r["mode"] == "live"]
        return {"total": len(runs), "live": len(live), "stored": len(runs) - len(live),
                "completed": sum(r["overall_status"] == "completed" for r in runs), "failed": sum(r["overall_status"] == "failed" for r in runs),
                "running_or_queued": sum(r["overall_status"] in ("running", "queued") for r in runs),
                "generated_regression_tests": sum(r["stages"]["synthesis"]["status"] == "completed" for r in runs),
                "validated_repairs": 0, "open_pull_requests": 0}
