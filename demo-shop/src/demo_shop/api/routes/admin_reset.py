"""Administrative reset and coverage tracking endpoints for automated testing and sandbox replay."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from demo_shop.api.dependencies import get_current_user
from demo_shop.config import get_settings
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.seed import reset_and_seed_database

try:
    import coverage
    _COVERAGE_AVAILABLE = True
except ImportError:
    coverage = None  # type: ignore
    _COVERAGE_AVAILABLE = False

router = APIRouter(prefix="/admin", tags=["Administration"])

# State for in-process/in-container coverage collector
_active_coverage_instance: Optional[Any] = None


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
    global _active_coverage_instance

    if not _COVERAGE_AVAILABLE or coverage is None:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Coverage tracking is unavailable: coverage.py is not installed in target environment.",
        )

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to trigger coverage instrumentation.",
        )

    try:
        if _active_coverage_instance is not None:
            try:
                _active_coverage_instance.stop()
                _active_coverage_instance.erase()
            except Exception:
                pass

        _active_coverage_instance = coverage.Coverage(
            source=["demo_shop"],
            data_file=None,  # in-memory only
            branch=False,
        )
        _active_coverage_instance.start()
        return APIResponse(
            status="success",
            message="Coverage instrumentation started successfully.",
            data={"active": True, "source": ["demo_shop"]},
        )
    except Exception as exc:
        _active_coverage_instance = None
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
    global _active_coverage_instance

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to retrieve coverage data.",
        )

    if _active_coverage_instance is None:
        return APIResponse(
            status="success",
            message="No active coverage session found.",
            data={"active": False, "files": {}},
        )

    try:
        _active_coverage_instance.stop()
        cov_data = _active_coverage_instance.get_data()
        
        # Extract executed lines per measured file
        files_coverage: Dict[str, List[int]] = {}
        for filename in cov_data.measured_files():
            lines = list(cov_data.lines(filename) or [])
            # Normalize filename to forward slashes
            norm_name = filename.replace("\\", "/")
            files_coverage[norm_name] = sorted(lines)

        _active_coverage_instance.erase()
        _active_coverage_instance = None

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
            "available": _COVERAGE_AVAILABLE,
            "active": _active_coverage_instance is not None,
        },
    )
