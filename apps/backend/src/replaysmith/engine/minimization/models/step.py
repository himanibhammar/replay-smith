"""Audit step model tracking minimization progress across iterations."""

from typing import Optional
from pydantic import BaseModel, Field

from replaysmith.engine.minimization.models.evaluation import EvaluationOutcome


class MinimizationStep(BaseModel):
    """Audit entry recording a single decision or iteration step during minimization."""

    step_number: int = Field(..., description="1-based step counter.")
    phase: str = Field(
        ...,
        description="Phase name: 'partition_reduction', 'complement_reduction', 'granularity_increase', 'minimality_verification', etc.",
    )
    partitions: int = Field(..., description="Active partition count n during this step.")
    candidate_id: str = Field(..., description="Candidate evaluated in this step.")
    candidate_hash: str = Field(..., description="Deterministic hash of candidate.")
    retained_count: int = Field(..., description="Interaction count in candidate.")
    outcome: EvaluationOutcome = Field(..., description="Evaluation outcome.")
    accepted: bool = Field(
        ...,
        description="Whether this candidate was accepted as the new reduced baseline.",
    )
    elapsed_time_seconds: float = Field(
        ...,
        description="Elapsed wall-clock time in seconds from start of minimization.",
    )
    notes: Optional[str] = Field(
        default=None,
        description="Diagnostic or heuristic notes explaining step.",
    )

