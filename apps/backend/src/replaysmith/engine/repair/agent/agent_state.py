"""Agent state, iteration accounting, and decision models for autonomous code repair."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.repair.models import PatchCandidate, PatchValidationResult


class AgentLifecycleState(str, Enum):
    """Lifecycle stages for the autonomous repair agent campaign."""
    CREATED = "CREATED"
    INVESTIGATING = "INVESTIGATING"
    GENERATING = "GENERATING"
    VALIDATING = "VALIDATING"
    REVISING = "REVISING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"
    PROVIDER_NOT_CONFIGURED = "PROVIDER_NOT_CONFIGURED"
    SANDBOX_UNAVAILABLE = "SANDBOX_UNAVAILABLE"


class AgentDecision(str, Enum):
    """Reasoning decision reached at the conclusion of an investigation or validation step."""
    CONTINUE_INVESTIGATION = "CONTINUE_INVESTIGATION"
    GENERATE_PATCH = "GENERATE_PATCH"
    REVISE_PATCH = "REVISE_PATCH"
    ACCEPT_CANDIDATE = "ACCEPT_CANDIDATE"
    REJECT_CANDIDATE = "REJECT_CANDIDATE"
    STOP_INSUFFICIENT_EVIDENCE = "STOP_INSUFFICIENT_EVIDENCE"
    STOP_BUDGET_EXHAUSTED = "STOP_BUDGET_EXHAUSTED"


class ToolExecutionRecord(BaseModel):
    """Telemetry record of a single controlled tool execution."""
    call_id: str = Field(..., description="Unique call ID.")
    tool_name: str = Field(..., description="Tool name.")
    arguments: Dict[str, Any] = Field(default_factory=dict, description="Redacted tool arguments.")
    output_summary: str = Field(default="", description="Summary of tool output.")
    error: Optional[str] = Field(default=None, description="Error message if tool execution failed.")
    duration_seconds: float = Field(default=0.0, description="Tool execution duration.")


class AgentIterationRecord(BaseModel):
    """Trace and telemetry of a single repair agent iteration."""
    iteration_index: int = Field(..., description="Zero-based iteration index.")
    hypothesis: str = Field(default="", description="Active root-cause hypothesis.")
    planned_repair: str = Field(default="", description="Planned minimal code modification.")
    tool_calls: List[ToolExecutionRecord] = Field(default_factory=list, description="Tools executed in iteration.")
    candidate_id: Optional[str] = Field(default=None, description="Candidate ID generated, if any.")
    candidate_patch_hash: Optional[str] = Field(default=None, description="SHA-256 hash of unified diff.")
    unified_diff_preview: Optional[str] = Field(default=None, description="Preview of proposed patch.")
    validation_status: Optional[str] = Field(default=None, description="Candidate validation outcome.")
    test_failure_summary: Optional[str] = Field(default=None, description="Summary of failed assertions/tests.")
    agent_interpretation: Optional[str] = Field(default=None, description="Agent's analysis of test output.")
    decision: AgentDecision = Field(..., description="Decision reached at end of iteration.")
    tokens_used: int = Field(default=0, description="Tokens consumed during this iteration.")
    duration_seconds: float = Field(default=0.0, description="Iteration elapsed time in seconds.")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of iteration recording.",
    )


class AgentState(BaseModel):
    """Comprehensive state tracking an autonomous repair campaign across iterations."""
    repair_id: str = Field(..., description="Unique repair campaign ID.")
    workflow_id: str = Field(..., description="Target failing workflow ID.")
    base_source_revision: str = Field(default="main", description="Target base source revision.")
    current_iteration: int = Field(default=0, description="Current iteration number.")
    max_iterations: int = Field(default=5, ge=1, le=10, description="Maximum permitted iterations.")
    lifecycle_state: AgentLifecycleState = Field(
        default=AgentLifecycleState.CREATED,
        description="Current lifecycle state.",
    )
    hypotheses: List[str] = Field(default_factory=list, description="Historical hypotheses formed.")
    files_inspected: List[str] = Field(default_factory=list, description="Files investigated by agent.")
    iterations: List[AgentIterationRecord] = Field(default_factory=list, description="Trace of all iterations.")
    previous_patch_hashes: List[str] = Field(default_factory=list, description="Hashes of previous candidate diffs.")
    current_candidate: Optional[PatchCandidate] = Field(default=None, description="Active patch candidate.")
    accepted_candidate: Optional[PatchCandidate] = Field(default=None, description="Accepted validated repair.")
    final_validation_result: Optional[PatchValidationResult] = Field(default=None, description="Validation of accepted fix.")
    final_decision: Optional[AgentDecision] = Field(default=None, description="Terminal agent decision.")
    total_tokens_used: int = Field(default=0, description="Total tokens consumed across all iterations.")
    total_duration_seconds: float = Field(default=0.0, description="Total wall-clock duration.")
    failure_reasons: List[str] = Field(default_factory=list, description="Documented failure causes if incomplete.")
    research_metrics: Dict[str, Any] = Field(default_factory=dict, description="Empirical research metrics.")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="State creation timestamp.",
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="State update timestamp.",
    )

