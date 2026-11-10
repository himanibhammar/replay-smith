"""Data models for independent patch review and evidence-based candidate selection."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ReviewCategory(str, Enum):
    DETERMINISTIC_VALIDATION = "DETERMINISTIC_VALIDATION"
    SAME_MODEL_REVIEW = "SAME_MODEL_REVIEW"
    INDEPENDENT_MODEL_REVIEW = "INDEPENDENT_MODEL_REVIEW"


class ReviewDecision(str, Enum):
    APPROVE = "APPROVE"
    REQUEST_REVISION = "REQUEST_REVISION"
    REJECT = "REJECT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class PatchReviewResult(BaseModel):
    """Multi-criterion evaluation of a candidate repair diff separating deterministic checks and model review."""
    review_id: str = Field(..., description="Unique review identifier.")
    candidate_id: str = Field(..., description="ID of patch candidate evaluated.")
    decision: ReviewDecision = Field(..., description="Review outcome recommendation.")
    review_category: ReviewCategory = Field(
        default=ReviewCategory.DETERMINISTIC_VALIDATION,
        description="Provenance classification distinguishing same-model vs independent vs deterministic validation.",
    )
    is_independent_review: bool = Field(
        default=False,
        description="True ONLY when a distinct independent model performed the LLM review.",
    )
    deterministic_checks: Dict[str, Any] = Field(
        default_factory=dict,
        description="Mandatory deterministic verification results (syntax, security, file boundaries, tampering).",
    )
    addresses_root_cause: bool = Field(default=False, description="Whether diff resolves root cause.")
    is_minimal: bool = Field(default=True, description="Whether diff makes only necessary changes.")
    preserves_functionality: bool = Field(default=True, description="Whether intended behavior is preserved.")
    unrelated_changes_detected: bool = Field(default=False, description="Whether irrelevant edits exist.")
    security_issues_detected: bool = Field(default=False, description="Whether vulnerability risks exist.")
    bypasses_tests: bool = Field(default=False, description="Whether patch disables assertions or mocks tests.")
    minimality_score: float = Field(default=0.8, ge=0.0, le=1.0, description="Quantitative minimality score.")
    explanation: str = Field(..., description="Detailed review critique and rationale.")
    suggested_refinements: List[str] = Field(default_factory=list, description="Targeted revision feedback.")
    reviewer_provider: str = Field(default="gemini", description="Provider used for review.")
    reviewer_model: str = Field(default="gemini-2.5-flash", description="Model used for review.")
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="Review timestamp.",
    )


class CandidateScore(BaseModel):
    """Deterministic score breakdown for candidate selection."""
    candidate_id: str = Field(..., description="Candidate evaluated.")
    overall_score: float = Field(default=0.0, description="Composite score (higher is better).")
    review_score: float = Field(default=0.0, description="Points awarded for independent review.")
    regression_test_score: float = Field(default=0.0, description="Points for regression test pass.")
    existing_test_score: float = Field(default=0.0, description="Points for existing test preservation.")
    invariant_score: float = Field(default=0.0, description="Points for financial business invariants.")
    minimality_score: float = Field(default=0.0, description="Points for code economy.")
    penalties: float = Field(default=0.0, description="Deductions for bloat or extra modified files.")
    is_eligible: bool = Field(default=False, description="Whether all mandatory validation gates passed.")
    selection_justification: str = Field(default="", description="Detailed rationale for selection or exclusion.")

