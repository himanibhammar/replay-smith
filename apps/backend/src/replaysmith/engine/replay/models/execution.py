"""Replay execution state and tracking models."""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ExecutionStatus(str, Enum):
    """Lifecycle status of a replay execution."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


class ReplayExecution(BaseModel):
    """State, metrics, and progress tracking for an active or completed replay run."""

    replay_id: str = Field(..., description="Unique identifier for this replay execution.")
    workflow_id: str = Field(..., description="Target workflow ID.")
    status: ExecutionStatus = Field(default=ExecutionStatus.PENDING, description="Current execution state.")
    start_time: Optional[datetime] = Field(default=None, description="Timestamp when execution began.")
    end_time: Optional[datetime] = Field(default=None, description="Timestamp when execution completed.")
    duration_ms: Optional[float] = Field(default=None, description="Total execution duration in milliseconds.")
    interactions_attempted: int = Field(default=0, ge=0, description="Total interactions executed.")
    interactions_successful: int = Field(default=0, ge=0, description="Interactions completed with expected status.")
    interactions_failed: int = Field(default=0, ge=0, description="Interactions triggering HTTP error or failure.")
    interactions_skipped: int = Field(default=0, ge=0, description="Interactions omitted due to prior blocking failure.")
    failure_classification: Optional[str] = Field(
        default=None, description="Overall failure category if execution did not fully succeed."
    )
    environment_metadata: Dict[str, Any] = Field(
        default_factory=dict, description="Captured target environment details (container ID, versions, ports)."
    )
    diagnostics: List[str] = Field(
        default_factory=list, description="Diagnostic logs, warnings, and informational trace events."
    )
    error_message: Optional[str] = Field(default=None, description="Fatal top-level abort reason if any.")
