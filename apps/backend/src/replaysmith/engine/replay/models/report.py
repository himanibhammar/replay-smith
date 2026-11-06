"""Replay execution report domain model."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from replaysmith.engine.replay.models.execution import ReplayExecution
from replaysmith.engine.replay.models.failure_signature import FailureSignature
from replaysmith.engine.replay.models.interaction_result import ReplayInteractionResult

CURRENT_REPLAY_REPORT_SCHEMA_VERSION = "1.0"


class ReplayReport(BaseModel):
    """Complete, self-contained record of a workflow replay execution attempt."""

    schema_version: str = Field(
        default=CURRENT_REPLAY_REPORT_SCHEMA_VERSION,
        description="Version of the replay report schema.",
    )
    replay_id: str = Field(..., description="Unique UUID for this replay execution.")
    workflow_id: str = Field(..., description="Target workflow ID replayed.")
    execution: ReplayExecution = Field(..., description="Overall execution status, metrics, and progress.")
    configuration_summary: Dict[str, Any] = Field(
        default_factory=dict, description="Summary of replay configuration and options used."
    )
    interaction_results: List[ReplayInteractionResult] = Field(
        default_factory=list, description="Step-by-step results for all attempted interactions."
    )
    observed_failure: Optional[FailureSignature] = Field(
        default=None, description="Detailed signature if a failure was observed."
    )
    reproduction_assessment: Optional[str] = Field(
        default=None,
        description="Assessment: 'REPRODUCED', 'NOT_REPRODUCED', 'PARTIALLY_REPRODUCED', 'INVALID_EXECUTION'.",
    )
    environment_fingerprint: Dict[str, Any] = Field(
        default_factory=dict, description="Metadata identifying target container/process and versions."
    )
    diagnostics: List[str] = Field(
        default_factory=list, description="Audit logs, timing notes, and execution notices."
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when report was synthesized.",
    )
