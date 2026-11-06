"""Pydantic request and response schemas for workflow minimization endpoints."""

from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class WorkflowMinimizeRequest(BaseModel):
    """Payload for triggering workflow minimization via ReplayDD or ddmin."""

    authorized_target_origin: str = Field(
        default="http://localhost:8001",
        description="Explicitly authorized root target URL.",
    )
    target_failure_hash: str = Field(
        ...,
        description="Structural failure fingerprint hash to preserve.",
    )
    target_interaction_id: Optional[str] = Field(
        default=None,
        description="Optional interaction ID that produced the target defect.",
    )
    algorithm: str = Field(
        default="replaydd",
        description="Minimization algorithm: 'replaydd' (default) or 'ddmin'.",
    )
    initial_partitions: int = Field(default=2, ge=2, le=50)
    min_partition_size: int = Field(default=1, ge=1)
    max_evaluations: int = Field(default=100, ge=1, le=500)
    max_duration_seconds: float = Field(default=300.0, gt=0.0, le=3600.0)
    candidate_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    dependency_grouping_enabled: bool = Field(default=True)
    probability_ranking_enabled: bool = Field(default=True)
    verify_1_minimality: bool = Field(default=True)
    cache_evaluations: bool = Field(default=True)
    state_reset_strategy: str = Field(default="database_clean_slate")
    execution_seed: Optional[str] = None
    secret_bindings: Dict[str, str] = Field(default_factory=dict)
    custom_parameters: Dict[str, Any] = Field(default_factory=dict)

