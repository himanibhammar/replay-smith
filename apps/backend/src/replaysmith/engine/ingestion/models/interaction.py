"""Normalized HTTP interaction representing an atomic Request-Response pair."""

from typing import Optional
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse


class NormalizedInteraction(BaseModel):
    """An atomic HTTP interaction linking a request to its observed response."""

    interaction_id: str = Field(..., description="Unique UUID for this interaction.")
    sequence_index: int = Field(..., ge=0, description="Chronological sequence position.")
    request: NormalizedRequest = Field(..., description="Normalized HTTP request.")
    response: Optional[NormalizedResponse] = Field(
        default=None,
        description="Captured HTTP response, or None if connection aborted.",
    )
    duration_ms: Optional[float] = Field(
        default=None,
        ge=0,
        description="End-to-end turnaround latency in milliseconds.",
    )
    is_api_call: bool = Field(
        default=True,
        description="True if interaction appears to be REST/API/JSON rather than static asset.",
    )
