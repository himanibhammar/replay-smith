"""Health and readiness monitoring endpoints."""

from datetime import datetime, timezone
from fastapi import APIRouter, Request, Response, status
from replaysmith.core.config import Settings, get_settings
from replaysmith.core.logging import get_correlation_id
from replaysmith.db.health import check_database_health, sanitize_db_error
from replaysmith.db.session import get_session_factory
from replaysmith.schemas.health import (
    ComponentHealth,
    LivenessData,
    LivenessResponse,
    ReadinessData,
    ReadinessResponse,
)

router = APIRouter(prefix="/health", tags=["Health"])


@router.get(
    "/live",
    response_model=LivenessResponse,
    status_code=status.HTTP_200_OK,
    summary="Liveness Probe",
    description="Validates process vitality without probing backing infrastructure.",
)
async def get_liveness(request: Request) -> LivenessResponse:
    """Return process vitality status and application metadata."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    data = LivenessData(
        alive=True,
        timestamp=datetime.now(timezone.utc),
        version=settings.app_version,
        environment=settings.environment,
    )
    return LivenessResponse(
        status="success",
        message="Backend process is alive.",
        data=data,
        correlation_id=get_correlation_id(),
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_200_OK: {"description": "All required dependencies are operational."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "One or more dependencies are unhealthy."},
    },
    summary="Readiness Probe",
    description="Validates that backing databases and services are reachable and ready to serve traffic.",
)
async def get_readiness(request: Request, response: Response) -> ReadinessResponse:
    """Evaluate backing database connectivity and report readiness."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    components: dict[str, ComponentHealth] = {}

    # 1. Database Connectivity Probe
    try:
        factory = get_session_factory()
        async with factory() as session:
            db_res = await check_database_health(session)
            components["database"] = ComponentHealth(
                status=db_res["status"],
                latency_ms=db_res.get("latency_ms"),
                dialect=db_res.get("dialect"),
                error=db_res.get("error"),
            )
    except Exception as exc:
        components["database"] = ComponentHealth(
            status="unhealthy",
            error=sanitize_db_error(str(exc)),
        )

    # 2. Redis Background Queue Probe (Extensible placeholder for Phase 2+)
    components["redis_queue"] = ComponentHealth(
        status="not_configured",
        error=None,
    )

    db_ready = components["database"].status == "healthy"
    overall_ready = db_ready

    if not overall_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        status_label = "error"
        msg = "Backend is not ready: database connectivity check failed."
    else:
        response.status_code = status.HTTP_200_OK
        status_label = "success"
        msg = "Backend is ready to serve requests."

    readiness_data = ReadinessData(
        ready=overall_ready,
        environment=settings.environment,
        version=settings.app_version,
        components=components,
    )

    return ReadinessResponse(
        status=status_label,
        message=msg,
        data=readiness_data,
        correlation_id=get_correlation_id(),
    )
