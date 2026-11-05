"""Domain models for derived workflow templates containing safe parameter rebinding placeholders."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.request import CookieItem, HeaderItem, QueryParamItem, RequestBody
from replaysmith.engine.ingestion.models.response import NormalizedResponse

CURRENT_TEMPLATE_SCHEMA_VERSION = "1.0"


class TemplatedRequest(BaseModel):
    """Normalized request with dynamic consumer values replaced by safe placeholders."""

    request_id: str
    sequence_index: int
    method: str
    original_url: str
    templated_url: str
    url_scheme: str
    host: str
    port: Optional[int] = None
    path: str
    query_params: List[QueryParamItem] = Field(default_factory=list)
    headers: List[HeaderItem] = Field(default_factory=list)
    cookies: List[CookieItem] = Field(default_factory=list)
    body: Optional[RequestBody] = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    placeholders_used: List[str] = Field(default_factory=list)


class TemplatedInteraction(BaseModel):
    """Atomic interaction pairing a templated request with the baseline observed response."""

    interaction_id: str
    sequence_index: int
    request: TemplatedRequest
    baseline_response: Optional[NormalizedResponse] = None
    placeholders_used: List[str] = Field(default_factory=list)


class WorkflowTemplate(BaseModel):
    """Derived versioned representation of a workflow with parameter rebinding placeholders."""

    workflow_id: str
    schema_version: str = CURRENT_TEMPLATE_SCHEMA_VERSION
    name: Optional[str] = None
    interactions: List[TemplatedInteraction] = Field(default_factory=list)
    total_placeholders: int = 0
    placeholder_mappings: Dict[str, str] = Field(
        default_factory=dict,
        description="Map of placeholder token expression to producer canonical pointer.",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
