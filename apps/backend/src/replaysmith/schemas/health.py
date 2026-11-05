"""Pydantic schemas for health monitoring and readiness probes."""

from datetime import datetime
from typing import Dict, Literal, Optional
from pydantic import BaseModel, Field
from replaysmith.schemas.common import APIResponse


class LivenessData(BaseModel):
    """Payload representing backend process vitality."""

    alive: bool = Field(default=True, description="Whether the backend process is running.")
    timestamp: datetime = Field(description="Server timestamp at probe execution.")
    version: str = Field(description="Active backend application version.")
    environment: str = Field(description="Deployment environment name.")


class ComponentHealth(BaseModel):
    """Detailed health status for a sub-system dependency (e.g. database, queue)."""

    status: Literal["healthy", "unhealthy", "disabled", "not_configured"] = Field(
        description="Operational health status of the component."
    )
    latency_ms: Optional[float] = Field(
        default=None, description="Roundtrip query/ping latency in milliseconds."
    )
    dialect: Optional[str] = Field(
        default=None, description="Identified engine dialect (e.g. postgresql, sqlite)."
    )
    error: Optional[str] = Field(
        default=None, description="Error details if unhealthy (credentials masked)."
    )


class ReadinessData(BaseModel):
    """Payload representing readiness to accept application traffic."""

    ready: bool = Field(description="Overall readiness flag.")
    environment: str = Field(description="Deployment environment name.")
    version: str = Field(description="Active backend application version.")
    components: Dict[str, ComponentHealth] = Field(
        description="Individual health status of backing infrastructure dependencies."
    )


class LivenessResponse(APIResponse[LivenessData]):
    """Standardized response envelope for /health/live."""
    pass


class ReadinessResponse(APIResponse[ReadinessData]):
    """Standardized response envelope for /health/ready."""
    pass
