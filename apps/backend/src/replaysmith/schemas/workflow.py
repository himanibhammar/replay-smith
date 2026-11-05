"""Pydantic schemas for workflow API request and response envelopes."""

from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, Field


class WorkflowIngestResponse(BaseModel):
    """Payload returned upon successfully parsing and normalizing a workflow."""

    workflow_id: str = Field(description="Unique workflow identifier.")
    name: Optional[str] = Field(default=None, description="User-assigned or inferred workflow name.")
    request_count: int = Field(default=0, description="Total number of normalized interactions.")
    validation_status: str = Field(description="Integrity status (VALID, VALID_WITH_WARNINGS, INVALID).")
    target_origin: Optional[str] = Field(default=None, description="Dominant destination origin/host.")
    errors: List[str] = Field(default_factory=list, description="Fatal integrity errors encountered.")
    warnings: List[str] = Field(default_factory=list, description="Non-fatal warnings or anomalies.")
    info: List[str] = Field(default_factory=list, description="Informational validation observations.")
    total_redactions: int = Field(default=0, description="Total count of redacted sensitive values.")
    artifact_saved: bool = Field(default=False, description="Whether the workflow artifact was persisted to disk.")
    artifact_path: Optional[str] = Field(default=None, description="Filesystem location of the stored artifact.")


class WorkflowDescriptorResponse(BaseModel):
    """Metadata summary of a stored workflow."""

    workflow_id: str = Field(description="Unique workflow identifier.")
    name: Optional[str] = Field(default=None, description="Workflow name.")
    created_at: Optional[datetime] = Field(default=None, description="Artifact creation timestamp.")
    request_count: int = Field(default=0, description="Interaction count.")
    target_origin: Optional[str] = Field(default=None, description="Dominant destination origin/host.")
    validation_status: str = Field(description="Validation status.")
