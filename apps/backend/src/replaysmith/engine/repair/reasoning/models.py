"""Data models for evidence-grounded root-cause hypotheses and structured repair plans."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class EvidenceCategory(str, Enum):
    OBSERVED_FACT = "OBSERVED_FACT"
    STATIC_INFERENCE = "STATIC_INFERENCE"
    MODEL_HYPOTHESIS = "MODEL_HYPOTHESIS"
    UNVERIFIED_ASSUMPTION = "UNVERIFIED_ASSUMPTION"


class EvidenceReference(BaseModel):
    """Categorized reference to an empirical observation or structural inference."""
    source: str = Field(..., description="Originating artifact or tool (e.g. 'ReplayDD', 'Ochiai', 'AST').")
    reference_id: str = Field(..., description="Identifier or line reference.")
    category: EvidenceCategory = Field(..., description="Epistemic status of the evidence.")
    description: str = Field(..., description="Verbatim statement or factual summary.")


class RepairHypothesis(BaseModel):
    """Rigorous, evidence-grounded explanation of the defect's root cause."""
    hypothesis_id: str = Field(..., description="Unique hypothesis identifier.")
    root_cause_description: str = Field(..., description="Precise technical description of the defect.")
    suspected_source_locations: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Locations suspected of containing or causing the bug (file_path, line_number, Ochiai score).",
    )
    supporting_evidence: List[EvidenceReference] = Field(
        default_factory=list,
        description="Empirical observations confirming this hypothesis.",
    )
    contradictory_evidence: List[EvidenceReference] = Field(
        default_factory=list,
        description="Observations or test cases that challenge or restrict this hypothesis.",
    )
    relevant_execution_path: List[str] = Field(
        default_factory=list,
        description="Sequence of function calls or branches traversed during failure reproduction.",
    )
    expected_business_behavior: str = Field(
        ...,
        description="Invariants and contract requirements that should be satisfied.",
    )
    actual_observed_behavior: str = Field(
        ...,
        description="Failing symptoms and erroneous calculations actually observed.",
    )
    confidence_level: float = Field(
        default=0.8,
        ge=0.0,
        le=1.0,
        description="Degree of empirical confidence based on supporting facts.",
    )
    confidence_rationale: str = Field(
        ...,
        description="Justification for confidence level distinguishing fact from assumption.",
    )
    proposed_correction: str = Field(
        ...,
        description="High-level description of the code correction required.",
    )
    potential_side_effects: List[str] = Field(
        default_factory=list,
        description="Possible unintended consequences or regression risks.",
    )
    evidence_references: Dict[str, Any] = Field(
        default_factory=dict,
        description="Pointers to upstream ReplaySmith artifacts (ReplayDD, Necessity Map, Localization, Synthesis).",
    )


class RepairPlan(BaseModel):
    """Structured plan specifying exact changes and validation gates before code modification."""
    plan_id: str = Field(..., description="Unique plan identifier.")
    hypothesis_id: str = Field(..., description="ID of guiding hypothesis.")
    hypothesis: RepairHypothesis = Field(..., description="Underlying root-cause hypothesis.")
    exact_intended_behavior: str = Field(..., description="Specific business contract to establish.")
    proposed_modification: str = Field(..., description="Exact algorithm or logic change.")
    files_expected_to_change: List[str] = Field(..., description="Repository-relative files to modify.")
    expected_patch_scope: str = Field(
        default="LOCAL_STATEMENT",
        description="Scope of change ('LOCAL_STATEMENT', 'METHOD_BODY', 'MULTI_FUNCTION', 'CROSS_FILE').",
    )
    potential_regressions: List[str] = Field(default_factory=list, description="Targeted regression risks.")
    tests_required_to_validate: List[str] = Field(
        default_factory=list,
        description="Tests required to pass before candidate acceptance.",
    )
    remaining_uncertainty: str = Field(
        default="None",
        description="Unresolved questions or assumptions prior to execution.",
    )

