"""Domain models for generic normalized workflow ingestion."""

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import (
    RedactionCategory,
    RedactionRecord,
    RedactionSummary,
    ValidationStatus,
    WorkflowMetadata,
    WorkflowSourceType,
)
from replaysmith.engine.ingestion.models.request import (
    CookieItem,
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
    RequestBody,
)
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.ingestion.models.workflow import (
    CURRENT_WORKFLOW_SCHEMA_VERSION,
    WORKFLOW_SCHEMA_VERSION_1_0,
    NormalizedWorkflow,
)

__all__ = [
    "CookieItem",
    "CURRENT_WORKFLOW_SCHEMA_VERSION",
    "HeaderItem",
    "NormalizedInteraction",
    "NormalizedRequest",
    "NormalizedResponse",
    "NormalizedWorkflow",
    "QueryParamItem",
    "RedactionCategory",
    "RedactionRecord",
    "RedactionSummary",
    "RequestBody",
    "ResponseBody",
    "ValidationStatus",
    "WORKFLOW_SCHEMA_VERSION_1_0",
    "WorkflowMetadata",
    "WorkflowSourceType",
]
