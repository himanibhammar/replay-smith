"""Domain models for Automated Program Repair (APR) in ReplaySmith."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field


class CandidateValidationStatus(str, Enum):
    """Validation status lifecycle states for a generated patch candidate."""
    GENERATED = "GENERATED"
    REJECTED = "REJECTED"
    APPLY_FAILED = "APPLY_FAILED"
    STATIC_VALIDATION_FAILED = "STATIC_VALIDATION_FAILED"
    REGRESSION_FAILED = "REGRESSION_FAILED"
    EXISTING_TESTS_FAILED = "EXISTING_TESTS_FAILED"
    VALIDATED = "VALIDATED"
    VALIDATION_INCOMPLETE = "VALIDATION_INCOMPLETE"


class RepairOutcome(str, Enum):
    """High-level outcome classification of a repair campaign."""
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"
    NO_VALID_PATCH = "NO_VALID_PATCH"
    GENERATION_FAILED = "GENERATION_FAILED"
    PROVIDER_NOT_CONFIGURED = "PROVIDER_NOT_CONFIGURED"
    ERROR = "ERROR"


class RepairConfiguration(BaseModel):
    """Configuration options governing context collection, patch generation, and validation."""
    max_candidates: int = Field(default=3, ge=1, le=10, description="Max candidate patches to generate.")
    context_line_window: int = Field(default=15, ge=3, le=50, description="Source lines before/after target.")
    max_context_tokens: int = Field(default=4000, ge=500, le=16000, description="Token/character ceiling for prompt.")
    provider_name: Optional[str] = Field(default=None, description="LLM provider name ('mock', 'openai', etc.).")
    model_name: Optional[str] = Field(default=None, description="Model identifier.")
    temperature: float = Field(default=0.2, ge=0.0, le=1.0, description="Sampling temperature.")
    timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0, description="Execution timeout for tests.")
    allowed_file_patterns: List[str] = Field(
        default_factory=lambda: ["*.py"],
        description="Glob patterns of files eligible for modification.",
    )
    prohibited_file_patterns: List[str] = Field(
        default_factory=lambda: ["*test*", "storage/*", ".git/*", "*conf*"],
        description="Glob patterns strictly prohibited from patch modification.",
    )
    run_existing_tests: bool = Field(default=True, description="Whether to execute existing test suite.")
    use_docker_sandbox: bool = Field(default=False, description="Whether to execute candidate application in restricted Docker container.")
    isolated_workspace_mode: str = Field(
        default="copy",
        description="Workspace isolation mechanism: 'copy', 'worktree', or 'in_place' (testing only).",
    )


class RepairRequest(BaseModel):
    """Client request initiating an Automated Program Repair campaign."""
    repair_id: str = Field(
        default_factory=lambda: f"repair-{uuid.uuid4().hex[:10]}",
        description="Unique repair campaign identifier.",
    )
    workflow_id: str = Field(..., description="Original failing workflow ID.")
    minimized_workflow_id: Optional[str] = Field(default=None, description="ReplayDD minimization report ID.")
    necessity_report_id: Optional[str] = Field(default=None, description="Necessity Map analysis report ID.")
    synthesis_id: Optional[str] = Field(default=None, description="Synthesized regression test ID.")
    localization_id: Optional[str] = Field(default=None, description="Fault localization report ID.")
    repository_path: str = Field(default="demo-shop/src", description="Target repository or source root.")
    base_source_revision: str = Field(default="main", description="Base Git commit or revision tag.")
    target_environment: str = Field(default="in_process_asgi", description="Target execution runtime.")
    repair_config: RepairConfiguration = Field(
        default_factory=RepairConfiguration,
        description="Configuration parameters.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of request creation.",
    )
    status: str = Field(default="PENDING", description="Campaign lifecycle status.")


class RepairContext(BaseModel):
    """Comprehensive evidence bundle collected across upstream stages to inform patch generation."""
    repair_id: str = Field(..., description="Associated repair ID.")
    workflow_id: str = Field(..., description="Target workflow ID.")
    failure_fingerprint: str = Field(..., description="Structural failure fingerprint H*.")
    failure_category: str = Field(default="HTTP_ERROR", description="Classification of failure.")
    minimized_interactions: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Ordered sequence of interactions retained by ReplayDD.",
    )
    dynamic_dependencies: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Redacted producer-consumer data flow relationships.",
    )
    trigger_interactions: List[int] = Field(
        default_factory=list,
        description="Interaction indices classified as TRIGGER.",
    )
    setup_interactions: List[int] = Field(
        default_factory=list,
        description="Interaction indices classified as SETUP.",
    )
    symptom_interactions: List[int] = Field(
        default_factory=list,
        description="Interaction indices classified as SYMPTOM (not root causes).",
    )
    unclear_interactions: List[int] = Field(
        default_factory=list,
        description="Interaction indices with UNCLEAR classification.",
    )
    synthesized_test_path: str = Field(..., description="Path to synthesized regression test.")
    synthesized_test_hash: str = Field(..., description="SHA-256 hash of exact synthesized test artifact.")
    synthesized_test_code: str = Field(..., description="Executable content of regression test.")
    test_assertions: List[str] = Field(
        default_factory=list,
        description="Key invariant and status assertions from regression test.",
    )
    localization_rankings: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Ranked suspicious locations from Ochiai analysis.",
    )
    suspicious_locations: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Target locations considered most suspicious.",
    )
    highest_tie_group_size: int = Field(
        default=1,
        description="Size of highest-scoring equivalence tie group.",
    )
    discrimination_grade: str = Field(
        default="LIMITED",
        description="Dimension B localization discrimination grade.",
    )
    spectrum_adequacy: str = Field(
        default="HIGH",
        description="Dimension A spectrum adequacy grade.",
    )
    source_code_context: Dict[str, str] = Field(
        default_factory=dict,
        description="Map of file path to source code context window.",
    )
    existing_tests_summary: Dict[str, Any] = Field(
        default_factory=dict,
        description="Information on existing test suite coverage.",
    )
    source_revision: str = Field(default="unknown", description="Application source revision.")
    environment_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Runtime environment provenance.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp of context compilation.",
    )


class PatchCandidate(BaseModel):
    """Candidate source-code repair proposed by a generator."""
    candidate_id: str = Field(
        default_factory=lambda: f"cand-{uuid.uuid4().hex[:10]}",
        description="Unique patch candidate ID.",
    )
    repair_id: str = Field(..., description="Associated repair ID.")
    candidate_description: str = Field(default="", description="High-level narrative of proposed fix.")
    hypothesis: str = Field(default="", description="Defect hypothesis explaining why this fix is needed.")
    unified_diff: str = Field(..., description="Standard unified diff representation of proposed change.")
    files_changed: List[str] = Field(default_factory=list, description="List of relative file paths modified.")
    lines_added: int = Field(default=0, description="Count of added lines in diff.")
    lines_removed: int = Field(default=0, description="Count of removed lines in diff.")
    structured_edits: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Validated structured source-edit operations from which unified_diff was materialized.",
    )
    structured_edits_sha256: Optional[str] = Field(
        default=None,
        description="SHA-256 digest of structured edit operations payload.",
    )
    edit_audit_records: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Cryptographic anchor audit records (file/snippet SHA-256, symbol, matched lines).",
    )
    generation_provider: str = Field(default="mock", description="Provider used for generation.")
    model_metadata: Dict[str, Any] = Field(default_factory=dict, description="Metadata from model generation.")
    source_revision: str = Field(default="main", description="Target base source revision.")
    generation_timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Generation timestamp.",
    )
    validation_status: CandidateValidationStatus = Field(
        default=CandidateValidationStatus.GENERATED,
        description="Current validation lifecycle state.",
    )
    rejection_reason: Optional[str] = Field(default=None, description="Reason for rejection if not validated.")


class PatchValidationResult(BaseModel):
    """Empirical multi-stage validation outcomes for a candidate patch."""
    candidate_id: str = Field(..., description="Candidate patch ID.")
    repair_id: str = Field(..., description="Associated repair campaign ID.")
    validation_status: CandidateValidationStatus = Field(..., description="Final validation status.")
    patch_application_result: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 1: Patch integrity and application result.",
    )
    syntax_validation_result: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 2: Syntax and AST validation result.",
    )
    static_validation_result: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 2: Static analysis and lint/type results.",
    )
    regression_test_result: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 3: Synthesized regression test execution result.",
    )
    existing_test_suite_result: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 4: Target application existing test suite result.",
    )
    buggy_baseline_result: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Baseline buggy application execution result (for contrast).",
    )
    fixed_reference_result: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Control fixed implementation execution result (for contrast).",
    )
    failure_fingerprint_comparison: Dict[str, Any] = Field(
        default_factory=dict,
        description="Stage 5: Structural failure fingerprint comparison.",
    )
    runtime_logs: List[str] = Field(default_factory=list, description="Diagnostic execution logs.")
    reproducibility_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Execution environment details.",
    )
    validated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Validation completion timestamp.",
    )
    duration_seconds: float = Field(default=0.0, description="Total validation duration.")


class RepairReport(BaseModel):
    """Root artifact reporting complete outcome, metrics, and evidence of a repair campaign."""
    schema_version: str = Field(default="1.0", description="Schema version of this report.")
    repair_id: str = Field(..., description="Unique repair campaign identifier.")
    workflow_id: str = Field(..., description="Target workflow ID.")
    outcome: RepairOutcome = Field(..., description="High-level campaign outcome.")
    candidates_generated_count: int = Field(default=0, description="Total candidates generated.")
    candidates_rejected_count: int = Field(default=0, description="Total candidates rejected before or during validation.")
    candidates_validated_count: int = Field(default=0, description="Total candidates achieving VALIDATED status.")
    accepted_candidate_id: Optional[str] = Field(default=None, description="ID of candidate accepted as repair.")
    accepted_patch_diff: Optional[str] = Field(default=None, description="Unified diff of accepted repair.")
    regression_test_result: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Regression test results for accepted candidate.",
    )
    existing_test_results: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Existing test suite results for accepted candidate.",
    )
    validation_evidence: Dict[str, Any] = Field(
        default_factory=dict,
        description="Empirical evidence supporting repair acceptance.",
    )
    limitations_and_uncertainty: List[str] = Field(
        default_factory=list,
        description="Documented scientific limitations, tie groups, and caveats.",
    )
    research_metrics: Dict[str, Any] = Field(
        default_factory=dict,
        description="Quantitative research metrics supporting publications.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Report timestamp.",
    )
    duration_seconds: float = Field(default=0.0, description="Total campaign duration in seconds.")

