"""Models for assertions planned and synthesized into regression tests."""

from enum import Enum
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class AssertionType(str, Enum):
    """Category of assertion verifying specific system behaviors."""

    HTTP_STATUS = "HTTP_STATUS"
    RESPONSE_SCHEMA = "RESPONSE_SCHEMA"
    BUSINESS_INVARIANT = "BUSINESS_INVARIANT"
    FINANCIAL_LEDGER = "FINANCIAL_LEDGER"
    STATE_INTEGRITY = "STATE_INTEGRITY"
    DYNAMIC_VALUE = "DYNAMIC_VALUE"


class AssertionProvenance(str, Enum):
    """Source of truth from which this assertion was derived."""

    USER_SPECIFIED = "USER_SPECIFIED"
    API_CONTRACT = "API_CONTRACT"
    CLEAN_EXECUTION = "CLEAN_EXECUTION"
    INFERRED_INVARIANT = "INFERRED_INVARIANT"
    SOURCE_ANALYSIS = "SOURCE_ANALYSIS"


class SynthesizedAssertion(BaseModel):
    """A concrete assertion to be generated into the regression test."""

    assertion_id: str = Field(..., description="Unique assertion identifier.")
    target_step_index: int = Field(..., description="Index of the step evaluated by this assertion.")
    assertion_type: AssertionType = Field(..., description="Category of assertion.")
    provenance: AssertionProvenance = Field(..., description="Evidence source justifying this assertion.")
    expression: str = Field(
        ...,
        description="Python assertion expression, e.g. 'resp.status_code == 201' or 'discount <= subtotal'.",
    )
    expected_value: Optional[Any] = Field(default=None, description="Expected value if applicable.")
    description: str = Field(default="", description="Human-readable explanation of the intended invariant.")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Confidence in this assertion's validity.")
    source_evidence: List[str] = Field(
        default_factory=list,
        description="Provenance records, schemas, or experiments supporting this assertion.",
    )
    unresolved_limitations: List[str] = Field(
        default_factory=list,
        description="Caveats, assumptions, or open questions regarding this assertion.",
    )
