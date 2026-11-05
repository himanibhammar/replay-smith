"""Structural location descriptor for extracted and referenced dynamic values."""

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class ReferenceLocationType(str, Enum):
    """Specific structural origin or destination location of a dynamic value."""

    JSON_POINTER = "JSON_POINTER"
    REQUEST_HEADER = "REQUEST_HEADER"
    RESPONSE_HEADER = "RESPONSE_HEADER"
    COOKIE = "COOKIE"
    URL_PATH_SEGMENT = "URL_PATH_SEGMENT"
    QUERY_PARAM = "QUERY_PARAM"
    FORM_FIELD = "FORM_FIELD"
    MULTIPART_FIELD = "MULTIPART_FIELD"
    REQUEST_BODY = "REQUEST_BODY"
    RESPONSE_BODY = "RESPONSE_BODY"


class ValueReference(BaseModel):
    """Precise structural reference to a value within a request or response interaction."""

    location_type: ReferenceLocationType = Field(
        ..., description="Structural container type where the value is located."
    )
    interaction_id: str = Field(..., description="UUID of the interaction containing this value.")
    sequence_index: int = Field(..., ge=0, description="0-indexed position in the workflow trace.")
    path: str = Field(
        ...,
        description="Canonical path/identifier expression (e.g. '#/data/id', 'Authorization', 'order_id', '/orders/{1}').",
    )
    segment_index: Optional[int] = Field(
        default=None,
        description="0-indexed segment position within a URL path or list if applicable.",
    )
    header_name: Optional[str] = Field(
        default=None, description="Exact header name if located in headers."
    )
    query_param_name: Optional[str] = Field(
        default=None, description="Exact query parameter name if located in query string."
    )
    query_param_occurrence: int = Field(
        default=0,
        ge=0,
        description="0-indexed occurrence index when multiple query parameters share the same key.",
    )
    cookie_name: Optional[str] = Field(
        default=None, description="Cookie name if located in Cookie or Set-Cookie."
    )
    form_field_name: Optional[str] = Field(
        default=None, description="Form or multipart field key name."
    )
    raw_representation: Optional[str] = Field(
        default=None, description="Textual representation of the surrounding field or line."
    )

    def to_canonical_pointer(self) -> str:
        """Produce an unambiguous canonical identifier string for this reference location."""
        loc = self.location_type.value.lower()
        if self.location_type == ReferenceLocationType.JSON_POINTER:
            clean_path = self.path if self.path.startswith("#") else f"#{self.path}"
            return f"interaction[{self.sequence_index}].{loc}{clean_path}"
        if self.header_name:
            return f"interaction[{self.sequence_index}].{loc}[{self.header_name}]"
        if self.query_param_name:
            return f"interaction[{self.sequence_index}].{loc}[{self.query_param_name}:{self.query_param_occurrence}]"
        if self.cookie_name:
            return f"interaction[{self.sequence_index}].{loc}[{self.cookie_name}]"
        if self.segment_index is not None:
            return f"interaction[{self.sequence_index}].{loc}[segment:{self.segment_index}]"
        return f"interaction[{self.sequence_index}].{loc}[{self.path}]"
