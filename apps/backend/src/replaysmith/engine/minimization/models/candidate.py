"""Candidate workflow models for workflow minimization."""

from typing import List, Optional
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.rebinding.models.template import WorkflowTemplate


class CandidateWorkflow(BaseModel):
    """Represents a reduced candidate workflow subset undergoing evaluation."""

    candidate_id: str = Field(
        default_factory=lambda: f"cand-{uuid.uuid4().hex[:10]}",
        description="Unique candidate evaluation identifier.",
    )
    parent_candidate_id: Optional[str] = Field(
        default=None,
        description="Parent candidate ID from which this candidate was derived.",
    )
    generation: int = Field(
        default=0,
        description="Iteration generation or depth in search tree.",
    )
    retained_interaction_ids: List[str] = Field(
        default_factory=list,
        description="Ordered list of retained interaction IDs from the original workflow.",
    )
    removed_interaction_ids: List[str] = Field(
        default_factory=list,
        description="Ordered list of removed interaction IDs from the original workflow.",
    )
    candidate_hash: str = Field(
        ...,
        description="Deterministic SHA-256 fingerprint of retained interaction IDs.",
    )
    partition_index: Optional[int] = Field(
        default=None,
        description="Partition index during delta debugging iteration.",
    )
    partition_count: Optional[int] = Field(
        default=None,
        description="Active partition count n during this iteration.",
    )
    is_complement: bool = Field(
        default=False,
        description="Whether this candidate is a complement partition (C_i).",
    )
    templated_workflow: Optional[WorkflowTemplate] = Field(
        default=None,
        description="The runnable templated workflow containing only retained interactions.",
    )
    estimated_noise_score: float = Field(
        default=0.0,
        description="Heuristic probability score indicating likelihood of containing noise.",
    )
    dependency_closed: bool = Field(
        default=False,
        description="Whether candidate has verified producer-consumer closure.",
    )

