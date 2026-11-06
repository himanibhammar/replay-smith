"""Evidence models for necessity analysis."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional
import uuid
from pydantic import BaseModel, Field

from replaysmith.engine.necessity.models.necessity import InteractionRole


class EvidenceType(str, Enum):
    """Categorical type of empirical evidence gathered from an experiment."""

    BASELINE_FAILURE_CONFIRMED = "BASELINE_FAILURE_CONFIRMED"
    DELETION_FAILURE_PRESERVED = "DELETION_FAILURE_PRESERVED"
    DELETION_FAILURE_LOST = "DELETION_FAILURE_LOST"
    STATE_INJECTION_RESTORES_FAILURE = "STATE_INJECTION_RESTORES_FAILURE"
    STATE_INJECTION_FAILS = "STATE_INJECTION_FAILS"
    INPUT_MUTATION_PREVENTS_FAILURE = "INPUT_MUTATION_PREVENTS_FAILURE"
    INPUT_MUTATION_PRESERVES_FAILURE = "INPUT_MUTATION_PRESERVES_FAILURE"
    SYMPTOM_ISOLATION_FAILURE_OBSERVED = "SYMPTOM_ISOLATION_FAILURE_OBSERVED"
    SYMPTOM_ISOLATION_FAILURE_ABSENT = "SYMPTOM_ISOLATION_FAILURE_ABSENT"
    SUBSTITUTION_FAILURE_PRESERVED = "SUBSTITUTION_FAILURE_PRESERVED"
    SUBSTITUTION_FAILURE_LOST = "SUBSTITUTION_FAILURE_LOST"
    DEPENDENCY_CONSUMER_EXISTS = "DEPENDENCY_CONSUMER_EXISTS"
    DEPENDENCY_NO_CONSUMER = "DEPENDENCY_NO_CONSUMER"


class EvidencePolarity(str, Enum):
    """Whether evidence supports or contradicts a given role hypothesis."""

    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    INCONCLUSIVE = "INCONCLUSIVE"


class EvidenceRecord(BaseModel):
    """An individual atomic piece of empirical evidence for an interaction's role."""

    evidence_id: str = Field(
        default_factory=lambda: f"ev-{uuid.uuid4().hex[:10]}",
        description="Unique evidence identifier.",
    )
    interaction_id: str = Field(..., description="Interaction ID this evidence pertains to.")
    experiment_id: Optional[str] = Field(default=None, description="Experiment that generated this evidence.")
    evidence_type: EvidenceType = Field(..., description="Categorical type of evidence.")
    target_role: InteractionRole = Field(..., description="Role hypothesis evaluated by this evidence.")
    polarity: EvidencePolarity = Field(..., description="Whether evidence supports or contradicts the role.")
    weight: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Relative strength or confidence weight of this evidence (0.0 to 1.0).",
    )
    description: str = Field(..., description="Human-readable explanation of this evidence.")
    observed_details: Dict[str, Any] = Field(
        default_factory=dict,
        description="Underlying raw data or experiment outcomes.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of evidence creation.",
    )

