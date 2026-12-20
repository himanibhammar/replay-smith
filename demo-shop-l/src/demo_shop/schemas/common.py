"""Standard API response schema envelopes."""

from typing import Generic, Literal, Optional, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    """Standardized response envelope."""

    status: Literal["success", "error"] = "success"
    message: str = Field(description="Summary message.")
    data: Optional[T] = Field(default=None, description="Response payload.")


class ErrorResponse(BaseModel):
    """Standardized error envelope."""

    status: Literal["error"] = "error"
    error_code: str
    message: str
    detail: Optional[object] = None
