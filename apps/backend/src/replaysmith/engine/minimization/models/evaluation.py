"""Evaluation outcome and result models for candidate workflows."""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.replay.models.failure_signature import FailureSignature


class EvaluationOutcome(str, Enum):
    """Categorical outcome of testing a candidate workflow against target failure oracle."""

    TARGET_FAILURE_PRESERVED = "TARGET_FAILURE_PRESERVED"
    DIFFERENT_FAILURE = "DIFFERENT_FAILURE"
    SUCCESS = "SUCCESS"
    INVALID_WORKFLOW = "INVALID_WORKFLOW"
    UNRESOLVED_REFERENCE = "UNRESOLVED_REFERENCE"
    AMBIGUOUS_DEPENDENCY = "AMBIGUOUS_DEPENDENCY"
    INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE_FAILURE"
    TIMEOUT = "TIMEOUT"
    EXECUTION_ERROR = "EXECUTION_ERROR"


class CandidateEvaluation(BaseModel):
    """Record of an oracle evaluation of a candidate workflow."""

    evaluation_id: str = Field(
        default_factory=lambda: f"eval-{uuid.uuid4().hex[:10]}",
        description="Unique evaluation identifier.",
    )
    candidate_id: str = Field(..., description="ID of candidate workflow evaluated.")
    candidate_hash: str = Field(..., description="Deterministic hash of candidate.")
    retained_interaction_count: int = Field(
        ...,
        description="Number of retained interactions in candidate.",
    )
    outcome: EvaluationOutcome = Field(
        ...,
        description="Oracle classification outcome.",
    )
    failure_signature: Optional[FailureSignature] = Field(
        default=None,
        description="Failure signature captured during candidate replay, if any.",
    )
    observed_failure_hash: Optional[str] = Field(
        default=None,
        description="Observed structural failure hash, if failure occurred.",
    )
    matches_target_failure: bool = Field(
        default=False,
        description="True if observed_failure_hash strictly equals target_failure_hash.",
    )
    duration_ms: float = Field(
        default=0.0,
        description="Evaluation duration in milliseconds.",
    )
    interactions_attempted: int = Field(
        default=0,
        description="Count of interactions replayed before completion or failure.",
    )
    interactions_successful: int = Field(
        default=0,
        description="Count of successful HTTP interactions.",
    )
    interactions_failed: int = Field(
        default=0,
        description="Count of failed HTTP interactions.",
    )
    cached: bool = Field(
        default=False,
        description="Whether evaluation outcome was served from cache.",
    )
    rejection_reason: Optional[str] = Field(
        default=None,
        description="Diagnostic explanation for invalid or rejected candidates.",
    )
    executed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of evaluation.",
    )

