"""Standardized API response models and envelopes."""

from typing import Generic, Literal, Optional, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    """Standardized top-level response envelope for ReplaySmith REST endpoints."""

    status: Literal["success", "error"] = Field(
        default="success", description="Outcome status of the requested operation."
    )
    message: str = Field(description="Human-readable summary message.")
    data: Optional[T] = Field(
        default=None, description="Typed payload returned by the endpoint."
    )
    correlation_id: Optional[str] = Field(
        default=None, description="Request correlation identifier for tracing."
    )


class ErrorResponse(BaseModel):
    """Standardized error envelope returned on failure."""

    status: Literal["error"] = "error"
    error_code: str = Field(description="Machine-readable error categorization code.")
    message: str = Field(description="Human-readable error explanation.")
    detail: Optional[object] = Field(default=None, description="Detailed error diagnostics or validation errors.")
    correlation_id: Optional[str] = Field(default=None, description="Request correlation identifier.")
