"""Append-only JSONL budget ledger with cross-process file locking and an atomic cumulative total.

The JSONL file is the source of truth; ``total.json`` is a derived cache rewritten atomically. State is always
rebuilt by replaying the ledger, so a crash (truncated last line, missing/corrupt total) cannot lose or invent spend.
Reservations left open by a crash stay reserved (fail closed).
"""

import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Union

from pydantic import BaseModel, Field

if sys.platform == "win32":  # pragma: no cover - platform branch
    import msvcrt
else:  # pragma: no cover
    import fcntl


class LedgerState(BaseModel):
    spent_inr: float = 0.0
    reserved_inr: float = 0.0
    spent_by_purpose: Dict[str, float] = Field(default_factory=dict)
    reserved_by_purpose: Dict[str, float] = Field(default_factory=dict)
    open_reservations: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    entries: int = 0
    reserve_count: int = 0


def _apply(state: LedgerState, e: Dict[str, Any]) -> None:
    kind, rid, purpose = e.get("kind"), str(e.get("request_id")), e.get("purpose", "unknown")
    cost = float(e.get("cost_inr", 0.0) or 0.0)
    if kind == "reserve":
        state.open_reservations[rid] = {"inr": cost, "purpose": purpose}
        state.reserve_count += 1
    elif kind in ("reconcile", "release"):
        state.open_reservations.pop(rid, None)
        state.spent_inr = round(state.spent_inr + cost, 6)
        state.spent_by_purpose[purpose] = round(state.spent_by_purpose.get(purpose, 0.0) + cost, 6)
    state.reserved_inr = round(sum(r["inr"] for r in state.open_reservations.values()), 6)
    rb: Dict[str, float] = {}
    for r in state.open_reservations.values():
        rb[r["purpose"]] = round(rb.get(r["purpose"], 0.0) + r["inr"], 6)
    state.reserved_by_purpose = rb
    state.entries += 1


class _Tx:
    def __init__(self, ledger: "BudgetLedger", state: LedgerState) -> None:
        self._ledger = ledger
        self.state = state

    def append(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        _apply(self.state, entry)
        entry = dict(entry)
        entry["cumulative_inr"] = self.state.spent_inr
        entry["reserved_inr"] = self.state.reserved_inr
        self._ledger._write_line(entry)
        return entry


class BudgetLedger:
    LOCK_TIMEOUT_SECONDS = 30.0

    def __init__(self, directory: Union[str, Path]) -> None:
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.dir / "ledger.jsonl"
        self.total_path = self.dir / "total.json"
        self.lock_path = self.dir / "ledger.lock"
        self._tlock = threading.RLock()

    @classmethod
    def from_repo(cls, repo_root: Union[str, Path]) -> "BudgetLedger":
        return cls(Path(repo_root) / "storage" / "budget")

    # -- locking -----------------------------------------------------------------------------
    @contextmanager
    def _file_lock(self) -> Iterator[None]:
        with self._tlock:
            fh = open(self.lock_path, "a+b")
            try:
                deadline = time.monotonic() + self.LOCK_TIMEOUT_SECONDS
                while True:
                    try:
                        if sys.platform == "win32":
                            fh.seek(0)
                            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() > deadline:
                            raise TimeoutError("Could not acquire budget ledger lock")
                        time.sleep(0.01)
                try:
                    yield
                finally:
                    if sys.platform == "win32":
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()

    @contextmanager
    def transaction(self) -> Iterator[_Tx]:
        """Exclusive section: replay state, let the caller append entries, then refresh total.json."""
        with self._file_lock():
            tx = _Tx(self, self._replay())
            yield tx
            self._write_total(tx.state)

    # -- storage -----------------------------------------------------------------------------
    def read_entries(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not self.ledger_path.exists():
            return out
        with open(self.ledger_path, "rb") as f:
            for raw in f.read().split(b"\n"):
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw.decode("utf-8"))
                except Exception:
                    continue  # truncated/corrupt line (crash mid-write) is ignored
                if isinstance(obj, dict):
                    out.append(obj)
        return out

    def _replay(self) -> LedgerState:
        state = LedgerState()
        for e in self.read_entries():
            _apply(state, e)
        return state

    def state(self) -> LedgerState:
        with self._file_lock():
            return self._replay()

    def _write_line(self, entry: Dict[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
        prefix = b""
        if self.ledger_path.exists() and self.ledger_path.stat().st_size > 0:
            with open(self.ledger_path, "rb") as f:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    prefix = b"\n"  # isolate a previously truncated line
        with open(self.ledger_path, "ab") as f:
            f.write(prefix + line.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())

    def _write_total(self, state: LedgerState) -> None:
        tmp = self.total_path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state.model_dump(), f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.total_path)
