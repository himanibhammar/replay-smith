"""Normalized HTTP request representations."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class HeaderItem(BaseModel):
    """Single HTTP header key-value pair, preserving duplicate header entries."""

    name: str = Field(..., description="Header name in canonical casing or original recorded format.")
    value: str = Field(default="", description="Header value (redacted if sensitive).")


class QueryParamItem(BaseModel):
    """Single URL query parameter key-value pair, preserving multi-value keys."""

    name: str = Field(..., description="Query parameter key name.")
    value: str = Field(default="", description="Query parameter string value.")


class CookieItem(BaseModel):
    """Captured cookie attribute breakdown."""

    name: str = Field(...)
    value: str = Field(default="")
    path: Optional[str] = None
    domain: Optional[str] = None
    expires: Optional[str] = None
    http_only: bool = Field(default=False)
    secure: bool = Field(default=False)


class RequestBody(BaseModel):
    """Payload details for an HTTP request."""

    mime_type: Optional[str] = Field(default=None, description="MIME content type (e.g. 'application/json').")
    raw_text: Optional[str] = Field(default=None, description="Raw text payload when UTF-8 decodable.")
    json_payload: Optional[Any] = Field(default=None, description="Structured parsed JSON object/array if applicable.")
    form_data: Optional[Dict[str, Any]] = Field(default=None, description="Parsed form key-value fields if form-urlencoded.")
    is_binary: bool = Field(default=False, description="Flag indicating opaque binary / non-text payload.")
    size_bytes: int = Field(default=0, ge=0, description="Payload size in bytes.")
    encoding: Optional[str] = Field(default=None, description="Character or compression encoding (e.g. 'base64').")


class NormalizedRequest(BaseModel):
    """Application-independent normalized representation of a single recorded HTTP request."""

    request_id: str = Field(..., description="Unique UUID identifier for this request.")
    sequence_index: int = Field(..., ge=0, description="0-indexed execution order within workflow.")
    method: str = Field(..., description="Uppercase HTTP method (e.g. GET, POST).")
    original_url: str = Field(..., description="Original raw recorded URL.")
    normalized_url: str = Field(..., description="Cleaned, normalized URL without tracking fragments.")
    url_scheme: str = Field(default="http", description="Protocol scheme ('http' or 'https').")
    host: str = Field(..., description="Host domain or IP address.")
    port: Optional[int] = Field(default=None, description="TCP port if non-standard.")
    path: str = Field(default="/", description="URL path component.")
    query_params: List[QueryParamItem] = Field(default_factory=list)
    headers: List[HeaderItem] = Field(default_factory=list)
    cookies: List[CookieItem] = Field(default_factory=list)
    body: Optional[RequestBody] = Field(default=None)
    mime_type: Optional[str] = None
    timestamp: datetime = Field(..., description="Capture timestamp of request invocation.")
    duration_ms: Optional[float] = Field(default=None, ge=0, description="Total request duration in milliseconds.")
    initiator: Optional[Dict[str, Any]] = Field(default=None, description="Browser initiator metadata (call stack, script).")
    correlation_id: Optional[str] = Field(default=None, description="Trace or parent correlation identifier.")

    def get_header(self, name: str) -> Optional[str]:
        """Case-insensitively retrieve the first matching header value."""
        target = name.lower()
        for h in self.headers:
            if h.name.lower() == target:
                return h.value
        return None

    def get_query_param(self, name: str) -> Optional[str]:
        """Retrieve the first matching query parameter value."""
        for q in self.query_params:
            if q.name == name:
                return q.value
        return None
