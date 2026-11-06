"""Canonical MinimizationReport artifact model."""

from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.minimization.models.evaluation import CandidateEvaluation
from replaysmith.engine.minimization.models.step import MinimizationStep


class MinimizationReport(BaseModel):
    """Canonical artifact summarizing a complete workflow minimization run."""

    schema_version: str = Field(default="1.0", description="Schema format version.")
    minimization_id: str = Field(..., description="Unique minimization identifier.")
    workflow_id: str = Field(..., description="Source workflow ID.")
    algorithm: str = Field(..., description="Minimization algorithm used ('replaydd' or 'ddmin').")
    target_failure_hash: str = Field(
        ...,
        description="Target structural failure fingerprint preserved.",
    )
    target_interaction_id: Optional[str] = Field(
        default=None,
        description="Target interaction ID producing defect, if known.",
    )
    original_interaction_count: int = Field(
        ...,
        description="Number of interactions in original un-minimized workflow.",
    )
    original_interaction_ids: List[str] = Field(
        default_factory=list,
        description="Interaction IDs of the original workflow.",
    )
    minimized_interaction_count: int = Field(
        ...,
        description="Number of interactions retained in minimized workflow.",
    )
    minimized_interaction_ids: List[str] = Field(
        default_factory=list,
        description="Interaction IDs retained in final minimized workflow.",
    )
    reduction_ratio: float = Field(
        default=0.0,
        description="Fraction of interactions removed: (original - minimized) / original.",
    )
    is_1_minimal: bool = Field(
        default=False,
        description="Whether final candidate has certified 1-minimality.",
    )
    total_evaluations: int = Field(
        default=0,
        description="Total candidate evaluations attempted (uncached live executions + cached hits).",
    )
    oracle_executions: int = Field(
        default=0,
        description="Actual live oracle executions performed against target environment (uncached).",
    )
    cached_evaluations: int = Field(
        default=0,
        description="Evaluations resolved via cache hit.",
    )
    invalid_candidates_avoided: int = Field(
        default=0,
        description="Invalid candidates rejected statically before execution.",
    )
    target_failures_observed: int = Field(
        default=0,
        description="Candidate evaluations that matched target failure.",
    )
    different_failures_observed: int = Field(
        default=0,
        description="Candidate evaluations that slipped to different failure.",
    )
    successes_observed: int = Field(
        default=0,
        description="Candidate evaluations that ran without failure.",
    )
    total_duration_seconds: float = Field(
        default=0.0,
        description="Total duration of minimization process in seconds.",
    )
    steps: List[MinimizationStep] = Field(
        default_factory=list,
        description="Sequence of minimization decisions and steps.",
    )
    evaluations: List[CandidateEvaluation] = Field(
        default_factory=list,
        description="All candidate evaluations conducted.",
    )
    final_candidate: Optional[CandidateWorkflow] = Field(
        default=None,
        description="Final retained candidate workflow structure.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Completion timestamp.",
    )

