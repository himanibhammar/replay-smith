"""Generic, application-independent normalized workflow schema."""

from datetime import datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import (
    RedactionSummary,
    ValidationStatus,
    WorkflowMetadata,
    WorkflowSourceType,
)

WORKFLOW_SCHEMA_VERSION_1_0 = "1.0"
CURRENT_WORKFLOW_SCHEMA_VERSION = WORKFLOW_SCHEMA_VERSION_1_0


class NormalizedWorkflow(BaseModel):
    """The canonical internal representation of an ingested and normalized HTTP workflow."""

    workflow_id: str = Field(..., description="Unique UUID for this workflow trace.")
    name: Optional[str] = Field(default=None, description="Human-readable title or label.")
    schema_version: str = Field(
        default=CURRENT_WORKFLOW_SCHEMA_VERSION,
        description="Version of the workflow schema (e.g. '1.0').",
    )
    source_type: WorkflowSourceType = Field(
        default=WorkflowSourceType.HAR_UPLOAD,
        description="Ingestion modality (HAR_UPLOAD, BROWSER_CAPTURE, MANUAL).",
    )
    source_metadata: WorkflowMetadata = Field(
        default_factory=WorkflowMetadata,
        description="Environment, client, and recorder provenance metadata.",
    )
    target_origin: Optional[str] = Field(
        default=None,
        description="Primary target base origin (e.g. 'https://api.example.com').",
    )
    capture_start_timestamp: Optional[datetime] = Field(
        default=None,
        description="Timestamp of the first recorded interaction.",
    )
    capture_end_timestamp: Optional[datetime] = Field(
        default=None,
        description="Timestamp of the final recorded interaction.",
    )
    interactions: List[NormalizedInteraction] = Field(
        default_factory=list,
        description="Ordered sequence of atomic HTTP interactions.",
    )
    request_count: int = Field(default=0, ge=0, description="Total number of interactions.")
    ingested_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when workflow was normalized by ReplaySmith.",
    )
    validation_status: ValidationStatus = Field(
        default=ValidationStatus.VALID,
        description="Validation classification (VALID, WARNINGS, INVALID).",
    )
    warnings: List[str] = Field(
        default_factory=list,
        description="Recoverable observations or non-fatal anomalies detected during normalization.",
    )
    errors: List[str] = Field(
        default_factory=list,
        description="Fatal validation errors preventing replay execution.",
    )
    redaction_summary: RedactionSummary = Field(
        default_factory=RedactionSummary,
        description="Audit metadata detailing credentials and sensitive fields sanitized.",
    )

    def is_executable(self) -> bool:
        """Indicate whether the workflow is free of fatal errors and ready for replay analysis."""
        return self.validation_status != ValidationStatus.INVALID and len(self.errors) == 0
