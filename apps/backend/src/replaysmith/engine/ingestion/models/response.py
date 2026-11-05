"""Normalized HTTP response representations."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.request import CookieItem, HeaderItem


class ResponseBody(BaseModel):
    """Payload details for an HTTP response."""

    mime_type: Optional[str] = Field(default=None, description="Response MIME content type.")
    raw_text: Optional[str] = Field(default=None, description="Decoded response text if decodable.")
    json_payload: Optional[Any] = Field(default=None, description="Parsed structured JSON body if applicable.")
    is_binary: bool = Field(default=False, description="Flag indicating opaque binary response.")
    size_bytes: int = Field(default=0, ge=0, description="Size in bytes.")
    encoding: Optional[str] = Field(default=None, description="Transfer or content encoding (e.g. 'base64').")


class NormalizedResponse(BaseModel):
    """Application-independent normalized representation of a recorded HTTP response."""

    status_code: int = Field(default=0, description="HTTP status code (0 if incomplete/aborted).")
    status_text: Optional[str] = Field(default="", description="HTTP status message (e.g. 'OK', 'Not Found').")
    headers: List[HeaderItem] = Field(default_factory=list)
    cookies: List[CookieItem] = Field(default_factory=list)
    body: Optional[ResponseBody] = Field(default=None)
    mime_type: Optional[str] = None
    body_size: int = Field(default=0, ge=0, description="Reported body size in bytes.")
    time_ms: Optional[float] = Field(default=None, ge=0, description="Response turnaround time in milliseconds.")
    redirect_url: Optional[str] = Field(default=None, description="Location target if response was a 3xx redirect.")
    error_message: Optional[str] = Field(default=None, description="Network failure details if request aborted.")
    is_incomplete: bool = Field(default=False, description="True if response was partially captured or failed.")
    cache_info: Optional[Dict[str, Any]] = Field(default=None, description="HTTP cache control headers or flags.")

    def get_header(self, name: str) -> Optional[str]:
        """Case-insensitively retrieve the first matching response header value."""
        target = name.lower()
        for h in self.headers:
            if h.name.lower() == target:
                return h.value
        return None
