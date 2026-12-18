"""Administrative reset and line-coverage endpoints (same contract as DemoShop's /admin routes)."""
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from task_board import config, db
from task_board.api import current_user, ok

router = APIRouter(prefix="/api/v1/admin")
_lock = threading.Lock()
_active = {"on": False, "session": None, "t0": None, "lines": {}}


class CovStart(BaseModel):
    session_id: Optional[str] = None
    force: bool = False


class CovStop(BaseModel):
    session_id: Optional[str] = None


def _admin(u):
    if config.ENVIRONMENT() == "production":
        raise HTTPException(403, "Admin hooks are disabled in production.")
    if not u["is_admin"]:
        raise HTTPException(403, "Administrator access required.")


def _trace(frame, event, arg):
    if event == "line":
        fn = frame.f_code.co_filename
        if "task_board" in fn and "site-packages" not in fn:
            _active["lines"].setdefault(fn.replace("\\", "/"), set()).add(frame.f_lineno)
    return _trace


def _untrace():
    sys.settrace(None)
    threading.settrace(None)
    for frame in sys._current_frames().values():
        while frame:
            frame.f_trace = None
            frame = frame.f_back


@router.post("/reset")
async def reset(u=Depends(current_user)):
    _admin(u)
    return ok(db.reset(), "TaskBoard database reset and seeded.")


@router.post("/coverage/start")
async def cov_start(b: CovStart, u=Depends(current_user)):
    _admin(u)
    with _lock:
        if _active["on"] and not b.force and time.time() - (_active["t0"] or 0) < 60:
            raise HTTPException(409, f"Coverage session '{_active['session']}' is already active.")
        _untrace()
        _active.update(on=True, session=b.session_id or f"cov-{uuid.uuid4().hex[:8]}", t0=time.time(), lines={})
        sys.settrace(_trace)
        threading.settrace(_trace)
    return ok({"session_id": _active["session"], "collector": "settrace"}, "Coverage started.")


@router.post("/coverage/stop")
async def cov_stop(b: CovStop, u=Depends(current_user)):
    _admin(u)
    with _lock:
        if not _active["on"]:
            return ok({"files": {}}, "No active coverage session found.")
        _untrace()
        files: Dict[str, List[int]] = {f: sorted(l) for f, l in _active["lines"].items()}
        sid = _active["session"]
        _active.update(on=False, session=None, t0=None, lines={})
    return ok({"session_id": sid, "files": files}, "Coverage stopped.")


@router.get("/coverage/status")
async def cov_status(u=Depends(current_user)):
    _admin(u)
    return ok({"available": True, "active": _active["on"], "session_id": _active["session"]})
