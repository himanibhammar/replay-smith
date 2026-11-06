"""Failure classification, signature, and stable fingerprint models."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class FailureCategory(str, Enum):
    """Broad categorization of observed replay failures."""

    TRANSPORT = "TRANSPORT"
    HTTP_PROTOCOL = "HTTP_PROTOCOL"
    APPLICATION_EXCEPTION = "APPLICATION_EXCEPTION"
    BUSINESS_INVARIANT = "BUSINESS_INVARIANT"
    AUTHENTICATION = "AUTHENTICATION"
    INFRASTRUCTURE = "INFRASTRUCTURE"
    UNKNOWN = "UNKNOWN"


class ResponseFingerprint(BaseModel):
    """Deterministic, normalized structural fingerprint of a failure response."""

    normalized_status_code: int = Field(..., description="Observed HTTP status code.")
    error_pattern: str = Field(..., description="Canonicalized error message or exception regex match.")
    failing_method: str = Field(..., description="HTTP method of failing request.")
    failing_path: str = Field(..., description="Normalized URL path component of failing request.")
    failing_step_index: int = Field(..., description="Sequence index of the failing interaction.")
    structural_hash: str = Field(
        ..., description="SHA-256 hash of invariant normalized failure attributes."
    )


class FailureSignature(BaseModel):
    """Empirical failure signature derived from actual replay execution evidence."""

    failure_category: FailureCategory = Field(..., description="High-level category of defect.")
    http_status: Optional[int] = Field(default=None, description="Terminal HTTP status code if applicable.")
    error_category: Optional[str] = Field(default=None, description="Specific error classification.")
    sanitized_error_message: Optional[str] = Field(
        default=None, description="Sanitized error description from response or transport."
    )
    failing_interaction_id: Optional[str] = Field(
        default=None, description="UUID of the interaction that triggered the failure."
    )
    sequence_index: Optional[int] = Field(
        default=None, description="Sequence position where failure occurred."
    )
    fingerprint: Optional[ResponseFingerprint] = Field(
        default=None, description="Normalized reproducible failure fingerprint."
    )
    evidence: Dict[str, Any] = Field(
        default_factory=dict, description="Supporting response headers, body snippets, and error payloads."
    )
    reproducibility_notes: List[str] = Field(
        default_factory=list, description="Observations regarding stability and reproducibility."
    )
