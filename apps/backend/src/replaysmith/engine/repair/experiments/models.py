"""Data models and manifests for controlled repair research experiments (E1-E4)."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ExperimentType(str, Enum):
    E1_ONE_SHOT = "E1_ONE_SHOT"
    E2_REPOSITORY_AWARE = "E2_REPOSITORY_AWARE"
    E3_ITERATIVE_EVIDENCE = "E3_ITERATIVE_EVIDENCE"
    E4_FULL_METHODOLOGY = "E4_FULL_METHODOLOGY"
    CODE_UNDERSTANDING_DIAGNOSTIC = "CODE_UNDERSTANDING_DIAGNOSTIC"


class ExperimentOutcome(str, Enum):
    SUCCESS = "SUCCESS"
    REGRESSION_FAILED = "REGRESSION_FAILED"
    EXISTING_FAILED = "EXISTING_FAILED"
    REVIEW_REJECTED = "REVIEW_REJECTED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    BLOCKED = "BLOCKED"
    ERROR = "ERROR"
    LIVE_REPAIR_SUCCESS = "LIVE_REPAIR_SUCCESS"
    LIVE_REPAIR_FAILED = "LIVE_REPAIR_FAILED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    SANDBOX_UNAVAILABLE = "SANDBOX_UNAVAILABLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ExperimentManifest(BaseModel):
    """Reproducible experimental manifest capturing the complete research lineage."""
    experiment_id: str = Field(..., description="Unique experiment identifier.")
    repair_id: str = Field(..., description="Target repair campaign ID.")
    experiment_type: ExperimentType = Field(..., description="Configuration mode (E1, E2, E3, E4).")
    provider_name: str = Field(..., description="Provider name (gemini, qwen, mock, openai).")
    model_identifier: str = Field(..., description="Configured model identifier.")
    model_version: Optional[str] = Field(default=None, description="Reported model version or snapshot.")
    prompt_version: str = Field(default="v1.0.0", description="Version of system and user prompt templates.")
    base_source_revision: str = Field(default="main", description="Git commit hash of target source.")
    regression_artifact_hash: str = Field(
        ...,
        description="SHA-256 hash of immutable synthesized regression test.",
    )
    replaydd_artifact_ref: Optional[str] = Field(default=None, description="Minimization report ID.")
    necessity_artifact_ref: Optional[str] = Field(default=None, description="Necessity Map report ID.")
    localization_artifact_ref: Optional[str] = Field(default=None, description="Fault localization report ID.")
    temperature: float = Field(default=0.2, description="Generation temperature.")
    iteration_budget: int = Field(default=1, description="Maximum iterations allowed.")
    token_budget: int = Field(default=4000, description="Context token budget limit.")
    candidate_patch_hashes: List[str] = Field(default_factory=list, description="SHA-256 digests of generated diffs.")
    reviewer_identity: Optional[str] = Field(default=None, description="Reviewer provider and model.")
    review_category: Optional[str] = Field(
        default=None,
        description="Provenance classification: DETERMINISTIC_VALIDATION, SAME_MODEL_REVIEW, or INDEPENDENT_MODEL_REVIEW.",
    )
    context_tokens_used: int = Field(default=0, description="Actual token footprint of retrieved repository context.")
    distinct_candidates_count: int = Field(default=0, description="Number of distinct valid materialized patches produced.")
    iterations_attempted: int = Field(default=0, description="Number of generation turns attempted.")
    structured_edit_responses: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Structured model responses, validation status, and edit audit records per iteration.",
    )
    source_anchors: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Baseline source anchors (file SHA-256, snippet SHA-256, symbol, lines) captured pre-run.",
    )
    materialized_diff_hashes: List[str] = Field(
        default_factory=list,
        description="SHA-256 hashes of deterministically materialized unified diffs.",
    )
    model_hypothesis: Dict[str, Any] = Field(default_factory=dict, description="Last structured hypothesis returned.")
    model_repair_plan: Dict[str, Any] = Field(default_factory=dict, description="Last structured repair plan returned.")
    target_descriptor: Dict[str, Any] = Field(
        default_factory=dict,
        description="Immutable server-selected target descriptor for Context-Locked Source Repair.",
    )
    source_region_hashes: Dict[str, Any] = Field(
        default_factory=dict,
        description="Cryptographic baseline hashes for target file and locked source region.",
    )
    context_package_text: str = Field(
        default="",
        description="Exact focused context package supplied to the model.",
    )
    candidate_records: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Per-candidate hashes, reasoning, validation status, and dependency requests.",
    )
    stage_breakdown: Dict[str, Any] = Field(
        default_factory=dict,
        description="Distinct stage outcome breakdown (reasoning, target selection, replacement, materialization, repair).",
    )
    docker_configuration: Dict[str, Any] = Field(
        default_factory=dict,
        description="Audited Docker sandbox hardening configuration and network isolation status.",
    )
    docker_inspection_evidence: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Captured docker inspect security evidence from candidate container executions.",
    )
    validation_results: Dict[str, Any] = Field(default_factory=dict, description="Test execution results.")
    docker_image_digest: Optional[str] = Field(default=None, description="Execution sandbox image digest.")
    canonical_integrity_verified: bool = Field(
        default=True,
        description="True if canonical source and regression artifacts matched SHA-256 before and after run.",
    )
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Run start timestamp.",
    )
    duration_seconds: float = Field(default=0.0, description="Total execution duration.")
    tokens_consumed: int = Field(default=0, description="Total tokens used.")
    api_cost_estimated: float = Field(default=0.0, description="Estimated API cost in USD.")
    final_outcome: ExperimentOutcome = Field(..., description="Final experimental outcome.")
    metrics: Dict[str, Any] = Field(default_factory=dict, description="Quantitative research metrics.")
    notes: List[str] = Field(default_factory=list, description="Qualitative observations or error notes.")
    failure_diagnostics: List[str] = Field(
        default_factory=list,
        description="Detailed per-iteration validation or anchor failure diagnostics.",
    )

