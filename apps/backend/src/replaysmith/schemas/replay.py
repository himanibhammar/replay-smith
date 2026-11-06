"""Pydantic request and response schemas for workflow replay endpoints."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.replay.models.configuration import (
    ExecutionMode,
    RedirectPolicy,
    StateResetStrategyType,
)


class WorkflowReplayRequest(BaseModel):
    """Payload for triggering a workflow replay."""

    authorized_target_origin: str = Field(
        default="http://localhost:8001",
        description="Explicitly authorized target base URL.",
    )
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.DOCKER,
        description="Target execution environment provider.",
    )
    bug_mode: bool = Field(
        default=False,
        description="Whether to run target in buggy mode (True) or clean/fixed mode (False).",
    )
    request_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    redirect_policy: RedirectPolicy = Field(default=RedirectPolicy.FOLLOW_SAME_ORIGIN)
    inter_request_delay_ms: float = Field(default=0.0, ge=0.0, le=60000.0)
    state_reset_strategy: StateResetStrategyType = Field(default=StateResetStrategyType.ADMIN_ENDPOINT)
    secret_bindings: Dict[str, str] = Field(default_factory=dict)
    execution_seed: Optional[str] = None
    environment_options: Dict[str, Any] = Field(default_factory=dict)


class VerifyReproductionRequest(BaseModel):
    """Payload for triggering a multi-run controlled failure reproduction verification."""

    authorized_target_origin: str = Field(
        default="http://localhost:8001",
        description="Explicitly authorized target base URL.",
    )
    execution_mode: ExecutionMode = Field(
        default=ExecutionMode.DOCKER,
        description="Target execution environment provider.",
    )
    repetitions: int = Field(
        default=3,
        ge=1,
        le=10,
        description="Number of runs in buggy and fixed modes (default 3 each).",
    )
    request_timeout_seconds: float = Field(default=30.0, gt=0.0, le=300.0)
    secret_bindings: Dict[str, str] = Field(default_factory=dict)
