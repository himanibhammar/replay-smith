"""Administrative reset and coverage tracking endpoints for automated testing and sandbox replay."""

import logging
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Set
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from demo_shop.api.dependencies import get_current_user
from demo_shop.config import get_settings
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.seed import reset_and_seed_database

logger = logging.getLogger("demo_shop.admin")

try:
    import coverage
    _COVERAGE_AVAILABLE = True
except ImportError:
    coverage = None  # type: ignore
    _COVERAGE_AVAILABLE = False

router = APIRouter(prefix="/admin", tags=["Administration"])


class CoverageStartRequest(BaseModel):
    """Configuration payload for starting coverage collection."""
    session_id: Optional[str] = Field(default=None, description="Explicit benchmark execution/session identifier.")
    force: bool = Field(default=False, description="Force override any active stale coverage session.")


class CoverageStopRequest(BaseModel):
    """Configuration payload for stopping coverage collection."""
    session_id: Optional[str] = Field(default=None, description="Session identifier to stop and collect.")


# State for in-process/in-container coverage collector
_coverage_lock = threading.Lock()
_active_coverage_instance: Optional[Any] = None
_active_coverage_active: bool = False
_active_session_id: Optional[str] = None
_active_session_start_time: Optional[float] = None
_SESSION_TIMEOUT_SECONDS: float = 60.0
_active_traced_lines: Dict[str, Set[int]] = {}


def _trace_dispatch(frame: Any, event: str, arg: Any) -> Any:
    """Native Python statement execution tracer covering sync and async functions."""
    if event == "line":
        co = frame.f_code
        fn = co.co_filename
        if "demo_shop" in fn and "site-packages" not in fn:
            norm_name = fn.replace("\\", "/")
            if norm_name not in _active_traced_lines:
                _active_traced_lines[norm_name] = set()
            _active_traced_lines[norm_name].add(frame.f_lineno)
    return _trace_dispatch


def _teardown_tracing_locked() -> None:
    """Internal helper to safely remove all trace hooks across threads and active frames."""
    sys.settrace(None)
    threading.settrace(None)
    for tid, frame in sys._current_frames().items():
        curr = frame
        while curr:
            curr.f_trace = None
            curr = curr.f_back


@router.post(
    "/reset",
    response_model=APIResponse[dict],
    status_code=status.HTTP_200_OK,
    summary="Reset and Seed Database",
)
async def admin_reset_database(
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Drop, recreate, and seed tables for testing/replay workflows (Admin only)."""
    settings = get_settings()
    if settings.environment == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Database reset hook is disabled in production environments.",
        )

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to trigger database reset.",
        )

    counts = await reset_and_seed_database()
    return APIResponse(
        status="success",
        message="DemoShop database reset and seeded successfully.",
        data=counts,
    )


@router.post(
    "/coverage/start",
    response_model=APIResponse[dict],
    status_code=status.HTTP_200_OK,
    summary="Start Runtime Line Coverage Collection",
)
async def admin_start_coverage(
    request: Optional[CoverageStartRequest] = None,
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Begin line-level coverage instrumentation within the running target environment."""
    global _active_coverage_instance, _active_coverage_active, _active_session_id, _active_session_start_time

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to trigger coverage instrumentation.",
        )

    req_session_id = request.session_id if request and request.session_id else None
    force_restart = request.force if request else False

    with _coverage_lock:
        now = time.time()
        # Check for active session conflict
        if _active_coverage_active:
            is_stale = (_active_session_start_time is not None and (now - _active_session_start_time) > _SESSION_TIMEOUT_SECONDS)
            if not is_stale and not force_restart:
                if req_session_id is not None and req_session_id != _active_session_id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Another coverage session '{_active_session_id}' is currently active. "
                            f"Provide force=true or wait for completion/timeout."
                        ),
                    )
            # Teardown previous tracing before starting fresh
            _teardown_tracing_locked()

        try:
            _active_traced_lines.clear()
            sys.settrace(_trace_dispatch)
            threading.settrace(_trace_dispatch)

            for tid, frame in sys._current_frames().items():
                curr = frame
                while curr:
                    curr.f_trace = _trace_dispatch
                    curr = curr.f_back

            _active_session_id = req_session_id or f"cov_{uuid.uuid4().hex[:8]}"
            _active_session_start_time = now
            _active_coverage_active = True

            logger.info("Started coverage collection session: %s", _active_session_id)
            return APIResponse(
                status="success",
                message="Coverage instrumentation started successfully.",
                data={
                    "active": True,
                    "session_id": _active_session_id,
                    "source": ["demo_shop"],
                },
            )
        except Exception as exc:
            _teardown_tracing_locked()
            _active_coverage_instance = None
            _active_coverage_active = False
            _active_session_id = None
            _active_session_start_time = None
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to start coverage instrumentation: {str(exc)}",
            )


@router.post(
    "/coverage/stop",
    response_model=APIResponse[dict],
    status_code=status.HTTP_200_OK,
    summary="Stop and Retrieve Runtime Line Coverage Data",
)
async def admin_stop_coverage(
    request: Optional[CoverageStopRequest] = None,
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Stop coverage instrumentation and return line-level coverage executed since start."""
    global _active_coverage_instance, _active_coverage_active, _active_session_id, _active_session_start_time

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to retrieve coverage data.",
        )

    req_session_id = request.session_id if request and request.session_id else None

    with _coverage_lock:
        if not _active_coverage_active and _active_coverage_instance is None:
            return APIResponse(
                status="success",
                message="No active coverage session found.",
                data={"active": False, "session_id": None, "files": {}},
            )

        if req_session_id is not None and _active_session_id is not None and req_session_id != _active_session_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Session ID mismatch: active session is '{_active_session_id}', requested '{req_session_id}'.",
            )

        closed_session_id = _active_session_id
        try:
            _teardown_tracing_locked()

            # Collect lines from native Python tracer
            files_coverage: Dict[str, List[int]] = {
                f: sorted(list(lines)) for f, lines in _active_traced_lines.items() if lines
            }

            _active_coverage_active = False
            _active_session_id = None
            _active_session_start_time = None
            _active_traced_lines.clear()

            logger.info("Stopped coverage session %s (collected %d files)", closed_session_id, len(files_coverage))
            return APIResponse(
                status="success",
                message="Coverage instrumentation stopped and collected.",
                data={
                    "active": False,
                    "session_id": closed_session_id,
                    "files": files_coverage,
                },
            )
        except Exception as exc:
            _teardown_tracing_locked()
            _active_coverage_instance = None
            _active_coverage_active = False
            _active_session_id = None
            _active_session_start_time = None
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to collect coverage data: {str(exc)}",
            )


@router.get(
    "/coverage/status",
    response_model=APIResponse[dict],
    status_code=status.HTTP_200_OK,
    summary="Check Runtime Coverage Collection Status",
)
async def admin_coverage_status(
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Report whether line-level coverage instrumentation is currently active."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to query coverage status.",
        )

    with _coverage_lock:
        active = _active_coverage_active or (_active_coverage_instance is not None)
        recorded_lines = sum(len(lines) for lines in _active_traced_lines.values())
        session_id = _active_session_id
        elapsed = round(time.time() - _active_session_start_time, 2) if _active_session_start_time else None

    return APIResponse(
        status="success",
        message="Coverage status queried.",
        data={
            "available": True,
            "active": active,
            "session_id": session_id,
            "elapsed_seconds": elapsed,
            "lines_recorded": recorded_lines,
            "limitations": [
                "Process-wide tracing: all requests concurrently executing in this process are captured.",
                "Sequential benchmark execution is recommended for strict execution spectra isolation.",
            ],
        },
    )
