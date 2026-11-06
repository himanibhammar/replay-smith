"""Minimization configuration model."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid
from pydantic import BaseModel, Field


class MinimizationConfiguration(BaseModel):
    """Configuration driving ReplayDD and baseline ddmin minimization runs."""

    minimization_id: str = Field(
        default_factory=lambda: f"min-{uuid.uuid4().hex[:12]}",
        description="Unique identifier for the minimization job.",
    )
    workflow_id: str = Field(..., description="ID of source workflow to minimize.")
    authorized_target_origin: str = Field(
        ...,
        description="Authorized root target origin (e.g. 'http://localhost:8001').",
    )
    target_failure_hash: str = Field(
        ...,
        description="Structural failure fingerprint hash that must be deterministically preserved.",
    )
    target_interaction_id: Optional[str] = Field(
        default=None,
        description="Optional interaction ID that produced the target defect.",
    )
    algorithm: str = Field(
        default="replaydd",
        description="Minimization algorithm: 'replaydd' or 'ddmin'.",
    )
    initial_partitions: int = Field(
        default=2,
        ge=2,
        description="Initial partition count n for delta debugging (default: 2).",
    )
    min_partition_size: int = Field(
        default=1,
        ge=1,
        description="Minimum partition granularity.",
    )
    max_evaluations: int = Field(
        default=100,
        ge=1,
        description="Maximum replay evaluations permitted in budget.",
    )
    max_duration_seconds: float = Field(
        default=300.0,
        gt=0.0,
        description="Maximum execution timeout for the entire minimization run.",
    )
    candidate_timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        description="Timeout per individual candidate evaluation.",
    )
    dependency_grouping_enabled: bool = Field(
        default=True,
        description="Whether to group producer-consumer sets into atomic candidate blocks.",
    )
    probability_ranking_enabled: bool = Field(
        default=True,
        description="Whether to order candidate evaluations by noise heuristics.",
    )
    verify_1_minimality: bool = Field(
        default=True,
        description="Whether to execute formal 1-minimality verification upon convergence.",
    )
    cache_evaluations: bool = Field(
        default=True,
        description="Whether to deduplicate candidate evaluations by candidate hash.",
    )
    state_reset_strategy: str = Field(
        default="database_clean_slate",
        description="Environment reset strategy before every candidate evaluation.",
    )
    execution_seed: Optional[str] = Field(
        default=None,
        description="Optional execution seed for deterministic runs.",
    )
    secret_bindings: Dict[str, str] = Field(
        default_factory=dict,
        description="Runtime credentials or secret overrides for replay.",
    )
    custom_parameters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Extensible custom parameters.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Creation timestamp.",
    )

