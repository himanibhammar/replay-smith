"""Administrative reset and coverage tracking endpoints for automated testing and sandbox replay."""

import logging
import sys
import threading
from typing import Any, Dict, List, Optional, Set
from fastapi import APIRouter, Depends, HTTPException, status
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

# State for in-process/in-container coverage collector
_active_coverage_instance: Optional[Any] = None
_active_coverage_active: bool = False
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
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Begin line-level coverage instrumentation within the running target environment."""
    global _active_coverage_instance, _active_coverage_active
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to trigger coverage instrumentation.",
        )

    try:
        _active_traced_lines.clear()
        sys.settrace(_trace_dispatch)
        threading.settrace(_trace_dispatch)

        for tid, frame in sys._current_frames().items():
            curr = frame
            while curr:
                curr.f_trace = _trace_dispatch
                curr = curr.f_back

        _active_coverage_active = True
        return APIResponse(
            status="success",
            message="Coverage instrumentation started successfully.",
            data={"active": True, "source": ["demo_shop"]},
        )
    except Exception as exc:
        sys.settrace(None)
        threading.settrace(None)
        _active_coverage_instance = None
        _active_coverage_active = False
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
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Stop coverage instrumentation and return line-level coverage executed since start."""
    global _active_coverage_instance, _active_coverage_active

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to retrieve coverage data.",
        )

    sys.settrace(None)
    threading.settrace(None)
    for tid, frame in sys._current_frames().items():
        curr = frame
        while curr:
            curr.f_trace = None
            curr = curr.f_back

    if not _active_coverage_active and _active_coverage_instance is None:
        return APIResponse(
            status="success",
            message="No active coverage session found.",
            data={"active": False, "files": {}},
        )

    _active_coverage_active = False

    try:
        # Collect lines from native Python tracer
        files_coverage: Dict[str, List[int]] = {
            f: sorted(list(lines)) for f, lines in _active_traced_lines.items() if lines
        }

        return APIResponse(
            status="success",
            message="Coverage instrumentation stopped and collected.",
            data={"active": False, "files": files_coverage},
        )
    except Exception as exc:
        _active_coverage_instance = None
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
    return APIResponse(
        status="success",
        message="Coverage status queried.",
        data={
            "available": True,
            "active": _active_coverage_active or (_active_coverage_instance is not None),
        },
    )
