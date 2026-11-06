"""Role classification and necessity outcome models."""

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
import uuid
from pydantic import BaseModel, Field


class InteractionRole(str, Enum):
    """Functional and causal role classification of a workflow interaction."""

    TRIGGER = "TRIGGER"
    SETUP = "SETUP"
    NOISE = "NOISE"
    SYMPTOM = "SYMPTOM"
    UNCLEAR = "UNCLEAR"


class ConfidenceLevel(str, Enum):
    """Categorical confidence level derived from weighted experimental evidence."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    VERY_LOW = "VERY_LOW"


class ClassificationStatus(str, Enum):
    """Status of interaction role classification."""

    CONFIRMED = "CONFIRMED"
    PROVISIONAL = "PROVISIONAL"
    INCONCLUSIVE = "INCONCLUSIVE"


class NecessityClassification(BaseModel):
    """Experimentally derived causal and functional classification of a workflow interaction."""

    interaction_id: str = Field(..., description="Unique ID of interaction classified.")
    interaction_index: Optional[int] = Field(default=None, description="0-based index in workflow sequence.")
    http_method: Optional[str] = Field(default=None, description="HTTP request method (GET, POST, etc.).")
    endpoint: Optional[str] = Field(default=None, description="HTTP URL or path.")
    primary_role: InteractionRole = Field(..., description="Primary classified interaction role.")
    secondary_roles: List[InteractionRole] = Field(
        default_factory=list,
        description="Secondary or supporting functional roles, if justified by evidence.",
    )
    confidence_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Evidence-derived confidence score between 0.0 and 1.0.",
    )
    confidence_level: ConfidenceLevel = Field(
        default=ConfidenceLevel.LOW,
        description="Categorical confidence level derived from confidence_score.",
    )
    classification_status: ClassificationStatus = Field(
        default=ClassificationStatus.PROVISIONAL,
        description="Verification status of the classification.",
    )
    supporting_evidence: List[str] = Field(
        default_factory=list,
        description="Human-readable summaries of evidence supporting the primary role.",
    )
    contradicting_evidence: List[str] = Field(
        default_factory=list,
        description="Human-readable summaries of observations contradicting the primary role.",
    )
    experiment_ids: List[str] = Field(
        default_factory=list,
        description="IDs of counterfactual experiments evaluating this interaction.",
    )
    explanation: str = Field(
        default="",
        description="Comprehensive narrative explanation of the interaction role and its evidence.",
    )
    unresolved_questions: List[str] = Field(
        default_factory=list,
        description="Open empirical questions or limitations regarding this interaction's role.",
    )

