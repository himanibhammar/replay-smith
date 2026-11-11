"""Typed schemas and manifests for controlled code-understanding and root-cause diagnostic evaluation."""

from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from replaysmith.engine.repair.experiments.models import ExperimentType


def _validate_unit_confidence(value: Any) -> float:
    """Strictly validate confidence values in [0.0, 1.0] without bool coercion or NaN."""
    if isinstance(value, bool):
        raise ValueError("Confidence must be a numeric float in [0.0, 1.0], not a boolean.")
    if not isinstance(value, (int, float)):
        raise ValueError(f"Confidence must be numeric in [0.0, 1.0], got {type(value).__name__}.")
    num = float(value)
    if math.isnan(num) or math.isinf(num) or num < 0.0 or num > 1.0:
        raise ValueError(f"Confidence must lie cleanly inside [0.0, 1.0], got {value}.")
    return round(num, 6)


def _ensure_non_empty_text(value: Any, field_name: str) -> str:
    """Ensure required string fields are genuinely strings with non-whitespace content."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Field '{field_name}' must be a non-empty string.")
    return value.strip()


def _ensure_string_list(value: Any, field_name: str) -> List[str]:
    """Validate lists of strings strictly without silently fabricating items."""
    if not isinstance(value, list):
        raise ValueError(f"Field '{field_name}' must be a list of strings.")
    cleaned: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"All items in '{field_name}' must be strings, got {type(item).__name__}.")
        if item.strip():
            cleaned.append(item.strip())
    return cleaned


class EvidenceCondition(str, Enum):
    """Progressively richer evidence conditions for controlled code-understanding experiments."""

    CONDITION_A = "CONDITION_A"
    CONDITION_A_PLUS = "CONDITION_A_PLUS"
    CONDITION_A_PLUS_V2 = "CONDITION_A_PLUS_V2"
    CONDITION_B = "CONDITION_B"
    CONDITION_C = "CONDITION_C"


class DiagnosticDecision(str, Enum):
    """Permitted diagnostic certainty classifications."""

    DIAGNOSIS_CONFIDENT = "DIAGNOSIS_CONFIDENT"
    DIAGNOSIS_UNCERTAIN = "DIAGNOSIS_UNCERTAIN"


class DiagnosticRunOutcome(str, Enum):
    """Outcome categories separating output/provider failures from valid diagnostic evaluations."""

    DIAGNOSIS_VALID = "DIAGNOSIS_VALID"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    INFRASTRUCTURE_FAILURE = "INFRASTRUCTURE_FAILURE"
    CANONICAL_TAMPER_ABORTED = "CANONICAL_TAMPER_ABORTED"


class ObservedFactItem(BaseModel):
    """Fact grounded directly in supplied source or artifact evidence."""

    model_config = ConfigDict(extra="forbid")

    fact: str = Field(..., min_length=1)
    source_reference: str = Field(..., min_length=1)
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("fact", "source_reference", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class DataFlowStep(BaseModel):
    """Single variable transformation traced across execution flow."""

    model_config = ConfigDict(extra="forbid")

    variable: str = Field(..., min_length=1)
    origin: str = Field(..., min_length=1)
    transformation: str = Field(..., min_length=1)
    destination: str = Field(..., min_length=1)

    @field_validator("variable", "origin", "transformation", "destination", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)


class CandidateRootCauseItem(BaseModel):
    """Competing root-cause hypothesis weighed against supporting and contradicting evidence."""

    model_config = ConfigDict(extra="forbid")

    location: str = Field(..., min_length=1)
    mechanism: str = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(default_factory=list)
    contradicting_evidence: List[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("location", "mechanism", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("supporting_evidence", "contradicting_evidence", mode="before")
    @classmethod
    def _val_list(cls, v: Any, info: Any) -> List[str]:
        return _ensure_string_list(v, info.field_name)

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class PrimaryDiagnosisItem(BaseModel):
    """Selected primary diagnosis identifying defect location, causal mechanism, and explanation."""

    model_config = ConfigDict(extra="forbid")

    location: str = Field(..., min_length=1)
    mechanism: str = Field(..., min_length=1)
    explanation: str = Field(..., min_length=1)
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("location", "mechanism", "explanation", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class BusinessContractAnalysis(BaseModel):
    """Expected business semantics vs observed behavior and violated invariant."""

    model_config = ConfigDict(extra="forbid")

    expected_behavior: str = Field(..., min_length=1)
    observed_behavior: str = Field(..., min_length=1)
    violated_invariant: str = Field(..., min_length=1)

    @field_validator("expected_behavior", "observed_behavior", "violated_invariant", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)


class DiagnosticResponse(BaseModel):
    """Strict structured root-cause diagnosis schema (zero patches or edits allowed)."""

    model_config = ConfigDict(extra="forbid")

    observed_facts: List[ObservedFactItem] = Field(..., min_length=1)
    data_flow_analysis: List[DataFlowStep] = Field(..., min_length=1)
    candidate_root_causes: List[CandidateRootCauseItem] = Field(..., min_length=1)
    primary_diagnosis: PrimaryDiagnosisItem
    business_contract_analysis: BusinessContractAnalysis
    missing_evidence: List[str]
    decision: DiagnosticDecision

    @field_validator("missing_evidence", mode="before")
    @classmethod
    def _val_missing(cls, v: Any) -> List[str]:
        return _ensure_string_list(v, "missing_evidence")


class EvidencePackage(BaseModel):
    """Cleanroom evidence bundle and SHA-256 provenance for Condition A, B, or C."""

    model_config = ConfigDict(frozen=True)

    condition: EvidenceCondition
    condition_label: str
    source_revision: str
    system_prompt: str
    user_prompt: str
    context_text: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    context_sha256: str
    combined_prompt_sha256: str
    estimated_tokens: int
    supplied_files_lines: Dict[str, List[int]] = Field(default_factory=dict)
    supplied_symbols: List[str] = Field(default_factory=list)
    allowed_source_references: List[str] = Field(default_factory=list)
    cleanroom_verified: bool = True
    supplied_artifacts_summary: Dict[str, Any] = Field(default_factory=dict)


class EvidenceReferenceAudit(BaseModel):
    """Deterministic validation report auditing whether cited references exist in supplied evidence."""

    total_references_checked: int = 0
    valid_references: List[str] = Field(default_factory=list)
    invented_references: List[str] = Field(default_factory=list)
    unsupported_claims: List[str] = Field(default_factory=list)
    contradicting_evidence_count: int = 0
    all_references_grounded: bool = True


class DimensionEvaluation(BaseModel):
    """Score and granular boolean sub-checks for one ground-truth rubric dimension."""

    score: float = Field(..., ge=0.0, le=1.0)
    subchecks: Dict[str, bool] = Field(default_factory=dict)
    notes: List[str] = Field(default_factory=list)


class GroundTruthEvaluation(BaseModel):
    """Independent ground-truth scoring across Dimensions A-E for a single diagnostic response."""

    rubric_version: str = "v1.8.0-diagnostic"
    root_cause_localization: DimensionEvaluation
    causal_explanation: DimensionEvaluation
    business_contract_understanding: DimensionEvaluation
    evidence_grounding: DimensionEvaluation
    calibration: DimensionEvaluation
    contradiction_evaluation: Optional[DimensionEvaluation] = None
    causal_chain_6step: Optional[DimensionEvaluation] = None
    reference_audit: EvidenceReferenceAudit
    exact_root_cause_localized: bool = False
    method_level_localized: bool = False
    causal_explanation_correct: bool = False
    complete_causal_chain_correct: bool = False
    complete_causal_chain_score: float = 0.0
    business_contract_understood: bool = False
    contradiction_detection_score: float = 0.0
    contradiction_handling_meaningful: bool = False
    unsupported_claim_rate: float = 0.0
    confidence_calibration_error: float = 0.0
    is_calibrated: bool = False
    parroting_failure_only: bool = False
    overall_score: float = 0.0


class DiagnosticExperimentManifest(BaseModel):
    """Immutable run manifest for one CODE_UNDERSTANDING_DIAGNOSTIC attempt."""

    experiment_id: str
    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    condition: EvidenceCondition
    attempt_number: int = Field(..., ge=1)
    execution_order: int = Field(..., ge=1)
    random_seed: int
    provider_name: str
    model_identifier: str
    model_version: Optional[str] = None
    returned_model: Optional[str] = None
    model_identity_matched: bool = False
    generation_params: Dict[str, Any] = Field(default_factory=dict)
    source_revision: str = "main"
    prompt_sha256: str
    context_sha256: str
    combined_prompt_sha256: str
    estimated_context_tokens: int = 0
    system_prompt_text: str
    user_prompt_text: str
    raw_response_text: str = ""
    output_sha256: Optional[str] = None
    normalized_diagnosis_sha256: Optional[str] = None
    repeated_output_of_run_id: Optional[str] = None
    repeated_semantics_of_run_id: Optional[str] = None
    parse_success: bool = False
    parse_error_code: Optional[str] = None
    parse_error_message: Optional[str] = None
    parsed_diagnosis: Optional[DiagnosticResponse] = None
    outcome: DiagnosticRunOutcome
    ground_truth_evaluation: Optional[GroundTruthEvaluation] = None
    latency_seconds: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    source_modification_detected: bool = False
    patch_generated: bool = False
    canonical_hashes_before: Dict[str, str] = Field(default_factory=dict)
    canonical_hashes_after: Dict[str, str] = Field(default_factory=dict)
    canonical_integrity_verified: bool = True
    error_message: Optional[str] = None
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class DiagnosticSuiteSummary(BaseModel):
    """Complete 18-run diagnostic study summary, execution schedule, and exploratory metrics."""

    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    rubric_version: str = "v1.8.0-diagnostic"
    random_seed: int
    total_planned_runs: int = 18
    total_completed_runs: int = 0
    execution_schedule: List[Dict[str, Any]] = Field(default_factory=list)
    run_ids: List[str] = Field(default_factory=list)
    aggregate_metrics: Dict[str, Any] = Field(default_factory=dict)
    by_model_metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    by_condition_metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    by_model_condition_metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    comparisons: Dict[str, Any] = Field(default_factory=dict)
    decision_gate: Dict[str, Any] = Field(default_factory=dict)
    canonical_integrity_verified: bool = True
    source_modification_detected: bool = False
    patch_generated: bool = False
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

