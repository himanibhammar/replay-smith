"""Per-interaction replay results and captured evidence models."""

from enum import Enum
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class InteractionStatus(str, Enum):
    """Execution status of an individual interaction within a workflow replay."""

    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"


class ReplayInteractionResult(BaseModel):
    """Captured telemetry, response metrics, and validation result for one interaction."""

    interaction_id: str = Field(..., description="UUID of the original recorded interaction.")
    sequence_index: int = Field(..., ge=0, description="0-indexed sequence position within workflow.")
    status: InteractionStatus = Field(..., description="Outcome of executing this interaction.")
    actual_method: str = Field(..., description="HTTP method dispatched.")
    actual_url: str = Field(..., description="Actual destination URL dispatched.")
    sanitized_request_headers: Dict[str, str] = Field(
        default_factory=dict, description="Request headers sent (redacted for credentials)."
    )
    request_body_summary: Optional[Dict[str, Any]] = Field(
        default=None, description="Summary of request body (size, mime-type, truncated non-sensitive preview)."
    )
    actual_status_code: Optional[int] = Field(
        default=None, description="HTTP status code received from target."
    )
    sanitized_response_headers: Dict[str, str] = Field(
        default_factory=dict, description="Response headers received from target."
    )
    response_body_summary: Optional[Dict[str, Any]] = Field(
        default=None, description="Summary of response payload (size, mime-type, sanitized preview)."
    )
    duration_ms: float = Field(default=0.0, ge=0.0, description="Round-trip latency in milliseconds.")
    expected_status_code: Optional[int] = Field(
        default=None, description="Status code originally observed in baseline HAR recording."
    )
    runtime_values_extracted: Dict[str, Any] = Field(
        default_factory=dict,
        description="Dynamic values extracted from actual response and added to runtime context.",
    )
    error_classification: Optional[str] = Field(
        default=None, description="Category of error if interaction failed or was blocked."
    )
    error_detail: Optional[str] = Field(
        default=None, description="Sanitized diagnostic message detailing failure reason."
    )
