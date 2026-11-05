"""Producer-consumer value dependency contracts and relationships."""

from enum import Enum
from typing import List, Optional
import uuid
from pydantic import BaseModel, Field
from replaysmith.engine.rebinding.models.value_reference import ValueReference


class DependencyClassification(str, Enum):
    """Categorization of confidence and certainty for a value dependency edge."""

    EXACT_MATCH = "EXACT_MATCH"
    HIGH_CONFIDENCE_INFERRED = "HIGH_CONFIDENCE_INFERRED"
    AMBIGUOUS_CANDIDATE = "AMBIGUOUS_CANDIDATE"
    PROTECTED_CREDENTIAL = "PROTECTED_CREDENTIAL"


class ValueDependency(BaseModel):
    """A directed dependency edge connecting a producer interaction response to a consumer request."""

    dependency_id: str = Field(
        default_factory=lambda: str(uuid.uuid4()),
        description="Globally unique identifier for this dependency relationship.",
    )
    producer_interaction_id: str = Field(
        ...,
        description="UUID of the interaction whose response generated this value.",
    )
    consumer_interaction_id: str = Field(
        ...,
        description="UUID of the interaction whose request consumed this value.",
    )
    producer_sequence_index: int = Field(
        ...,
        ge=0,
        description="0-indexed sequence position of the producing interaction.",
    )
    consumer_sequence_index: int = Field(
        ...,
        ge=0,
        description="0-indexed sequence position of the consuming interaction.",
    )
    producer_reference: ValueReference = Field(
        ...,
        description="Exact location where the value was generated in the producer response.",
    )
    consumer_reference: ValueReference = Field(
        ...,
        description="Exact location where the value was consumed in the consumer request.",
    )
    matching_method: str = Field(
        ...,
        description="Matching heuristic used (e.g. 'exact_string', 'json_pointer_to_url_path', 'pseudonym_match').",
    )
    confidence_score: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Estimated correlation confidence from 0.0 (uncertain) to 1.0 (exact certainty).",
    )
    evidence: List[str] = Field(
        default_factory=list,
        description="Audit list of rationales and matching evidence supporting this dependency.",
    )
    classification: DependencyClassification = Field(
        default=DependencyClassification.HIGH_CONFIDENCE_INFERRED,
        description="Certainty classification of the dependency edge.",
    )
    is_confirmed: bool = Field(
        default=True,
        description="True if dependency has high confidence or exact match without unresolved ambiguity.",
    )
    placeholder: Optional[str] = Field(
        default=None,
        description="Assigned placeholder template expression (e.g. '{{value.producer_id.response.body#/order_id}}').",
    )
    matched_value_preview: Optional[str] = Field(
        default=None,
        description="Truncated representation of the matched value for diagnostics (redacted if sensitive).",
    )
