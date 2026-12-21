"""Append-only ``events.jsonl`` in the same line shape the existing UI run store uses (run_id, seq, ts, stage, kind, source, payload), plus ``demo_stage``.

Payloads carry counts, hashes, labels and artifact paths only: never secrets, prompts, completions, held-out text or ground-truth text.
``source`` is one of LIVE / STORED / FIXTURE / MOCK (lower case on the wire: live, stored, fixture, mock). Stored results are never labelled live."""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

SOURCES = ("live", "stored", "fixture", "mock", "none")
KINDS = ("run_created", "run_started", "stage_started", "stage_completed", "stage_failed", "stage_status", "log", "run_completed", "run_failed", "awaiting_approval")
# the existing UI stage ids a demo stage maps onto (None: shown from demo_stage only)
UI_STAGE = {"setup": None, "har": "har_ingestion", "detect": "replay", "replay": "replay", "minimize": "minimization", "analysis": "necessity", "evidence": None,
            "repair": "repair", "validate": "sandbox", "pr_package": "github_pr", "final": None}
_SECRET = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|sk-[0-9A-Za-z]{20,}|C:\\\\?Users\\\\?[^\\\\\s\"']+", re.I)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def scrub(obj):
    """Recursively replace anything that looks like a key, token or a user-profile path."""
    if isinstance(obj, str):
        return _SECRET.sub("[redacted]", obj)
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj


class EventLog:
    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.path = Path(run_dir) / "events.jsonl"
        self.run_id = run_id
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)
        self._seq = self._last_seq()

    def _last_seq(self) -> int:
        last = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                last = max(last, int(json.loads(line)["seq"]))
            except (ValueError, KeyError):
                continue
        return last

    def emit(self, kind: str, demo_stage: Optional[str], payload: Optional[dict] = None, source: str = "live") -> dict:
        if kind not in KINDS or source not in SOURCES:
            raise ValueError(f"bad event kind or source: {kind}/{source}")
        with self._lock:
            self._seq += 1
            ev = {"run_id": self.run_id, "seq": self._seq, "ts": now(), "stage": UI_STAGE.get(demo_stage) if demo_stage else None, "demo_stage": demo_stage,
                  "kind": kind, "source": source, "payload": scrub(payload or {})}
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, separators=(",", ":")) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return ev

    def read(self, after: int = 0) -> list:
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue                                  # a torn last line is ignored, never invented
            if ev["seq"] > after:
                out.append(ev)
        return out
