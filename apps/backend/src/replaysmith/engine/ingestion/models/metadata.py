"""Metadata, enumeration, and redaction audit schemas for generic workflows."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class WorkflowSourceType(str, Enum):
    """Origin modality from which a workflow trace was captured or imported."""

    HAR_UPLOAD = "HAR_UPLOAD"
    BROWSER_CAPTURE = "BROWSER_CAPTURE"  # Reserved for future interactive capture
    MANUAL = "MANUAL"                    # Reserved for programmatically defined traces


class ValidationStatus(str, Enum):
    """Validation posture of the normalized workflow."""

    VALID = "VALID"
    WARNINGS = "WARNINGS"
    INVALID = "INVALID"


class RedactionCategory(str, Enum):
    """Categorization of sensitive information identified during redaction."""

    AUTHORIZATION_HEADER = "AUTHORIZATION_HEADER"
    SESSION_COOKIE = "SESSION_COOKIE"
    API_KEY = "API_KEY"
    PASSWORD = "PASSWORD"
    CREDIT_CARD = "CREDIT_CARD"
    TOKEN_SECRET = "TOKEN_SECRET"
    PERSONAL_DATA = "PERSONAL_DATA"
    QUERY_PARAM = "QUERY_PARAM"
    OTHER = "OTHER"


class RedactionRecord(BaseModel):
    """Audit record of a single redacted or pseudonymized token/attribute."""

    field_path: str = Field(
        ...,
        description="JSON path or structural location (e.g. 'headers.authorization', 'body.password').",
    )
    category: RedactionCategory = Field(
        ...,
        description="Classification category of the detected sensitive value.",
    )
    is_pseudonymized: bool = Field(
        default=True,
        description="True if value was replaced with a consistent pseudo-identifier; False if masked/dropped.",
    )
    pseudo_value: Optional[str] = Field(
        default=None,
        description="Non-reversible pseudonym token (e.g. 'PSEUDO_AUTH_a1b2c3d4'). Never contains raw secret.",
    )


class RedactionSummary(BaseModel):
    """Aggregate audit report of sensitive data redaction applied to a workflow."""

    total_redactions: int = Field(default=0, ge=0)
    complete: bool = Field(
        default=True,
        description="Indicates whether all recognized sensitive fields were cleanly redacted.",
    )
    categories_found: List[RedactionCategory] = Field(default_factory=list)
    records: List[RedactionRecord] = Field(default_factory=list)
    notes: Optional[str] = None

    @property
    def redactions_by_category(self) -> Dict[str, int]:
        """Return breakdown count of redactions by category string."""
        counts: Dict[str, int] = {}
        for r in self.records:
            cat_name = r.category.value if hasattr(r.category, "value") else str(r.category)
            counts[cat_name] = counts.get(cat_name, 0) + 1
        return counts


class WorkflowMetadata(BaseModel):
    """General provenance and recording environment metadata."""

    creator: Optional[str] = Field(
        default=None,
        description="Tool, library, or agent that recorded the trace (e.g., 'Chrome DevTools', 'Playwright').",
    )
    browser: Optional[str] = None
    browser_version: Optional[str] = None
    os: Optional[str] = None
    environment: Optional[str] = None
    client_ip: Optional[str] = None
    extra: Dict[str, Any] = Field(default_factory=dict)
