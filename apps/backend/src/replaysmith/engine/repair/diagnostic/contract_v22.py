"""Versioned v2.2 diagnostic response contract aligning Stage 4/6 localization and Stage 5/6 falsification."""

import json
import math
import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, ValidationError

from replaysmith.engine.repair.diagnostic.models import (
    BusinessContractAnalysis,
    DataFlowStep,
    DiagnosticDecision,
    ObservedFactItem,
    _ensure_non_empty_text,
    _ensure_string_list,
    _validate_unit_confidence,
)
from replaysmith.engine.repair.diagnostic.parser import (
    FORBIDDEN_PATCH_TOP_LEVEL_KEYS,
    _contains_forbidden_diff_text,
)
from replaysmith.engine.repair.diagnostic.protocol import (
    StageBusinessContract,
    StageObservedFact,
    _parse_strict_bool,
    _parse_strict_decimal,
)
from replaysmith.engine.repair.edits import StructuredResponseParser

CONTRACT_VERSION_V22 = "v2.2-diagnostic-contract"

_STAGE_DEFERENCE_RE = re.compile(
    r"\b(?:"
    r"as\s+(?:identified|noted|stated|shown|found|listed)\s+(?:above|earlier|previously|in\s+stage\s*\d)|"
    r"as\s+above|same\s+as\s+above|refer\s+above|"
    r"see\s+stage\s*\d|same\s+as\s+stage\s*\d|refer\s+to\s+stage\s*\d|"
    r"identified\s+above|above\s+stage|"
    r"refer(?:ring)?\s+to\s+(?:the\s+)?(?:previous|prior|earlier|preceding|above)\s+(?:stage|section|step|analysis|finding|localization)|"
    r"see\s+(?:the\s+)?(?:previous|prior|earlier|preceding|above)\s+(?:stage|section|step|analysis|finding|localization)|"
    r"(?:same|identical)\s+(?:as|to)\s+(?:what\s+(?:was|is)\s+)?(?:(?:identified|shown|noted|stated|computed|present)\s+)?(?:in\s+)?(?:the\s+)?(?:stage|step)\s*[1-5]|"
    r"(?:already|previously|earlier)\s+(?:identified|localized|established|computed|stated|documented)\s+(?:in\s+)?(?:stage\s*[1-5]|(?:the\s+)?(?:earlier|prior)\s+stage|above)|"
    r"(?:per|from)\s+stage\s*[1-5](?:\s+(?:above|earlier))?"
    r")\b",
    re.IGNORECASE,
)

_DIFF_HEADER_RE = re.compile(r"(^|\n)---\s+a/.*\n\+\+\+\s+b/", re.MULTILINE)


def _ensure_no_stage_deference(text: str, field_name: str) -> str:
    """Reject Stage 6 fields that merely point back to Stage 4 or earlier prose."""
    if _STAGE_DEFERENCE_RE.search(text):
        raise ValueError(
            f"Field '{field_name}' must independently state concrete details rather than deferring to an earlier stage ({text!r})."
        )
    return text


def _parse_strict_line_number(value: Any, field_name: str) -> int:
    """Parse strictly positive integer line number without bool or float coercion."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"Line number field '{field_name}' must be an integer >= 1, got {type(value).__name__} ({value!r})."
        )
    if value < 1:
        raise ValueError(f"Line number field '{field_name}' must be >= 1, got {value}.")
    return value


class Stage3ArithmeticVerificationV22(BaseModel):
    """Stage 3 explicit numerical verification distinguishing inputs, operation, and results."""

    model_config = ConfigDict(extra="forbid")

    subtotal_observed: str
    discount_value_observed: str
    discount_type_observed: str = Field(..., min_length=1)
    operation_expression: str = Field(..., min_length=1)
    expected_fixed_discount: str
    observed_computed_discount: str
    discount_difference: str
    observed_exceeds_subtotal: bool
    derived_calculation_notes: List[str] = Field(default_factory=list)

    @field_validator(
        "subtotal_observed",
        "discount_value_observed",
        "expected_fixed_discount",
        "observed_computed_discount",
        "discount_difference",
        mode="before",
    )
    @classmethod
    def _val_dec(cls, v: Any, info: Any) -> str:
        return _parse_strict_decimal(v, info.field_name)

    @field_validator("discount_type_observed", "operation_expression", mode="before")
    @classmethod
    def _val_str(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("observed_exceeds_subtotal", mode="before")
    @classmethod
    def _val_bool(cls, v: Any, info: Any) -> bool:
        return _parse_strict_bool(v, info.field_name)

    @field_validator("derived_calculation_notes", mode="before")
    @classmethod
    def _val_notes(cls, v: Any) -> List[str]:
        return _ensure_string_list(v, "derived_calculation_notes")


class Stage4SourceLocalizationV22(BaseModel):
    """Stage 4 explicit source coordinate identification using structured line bounds."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(..., min_length=1)
    class_name: str = Field(..., min_length=1)
    method_name: str = Field(..., min_length=1)
    line_start: int
    line_end: int
    defective_statement: str = Field(..., min_length=1)
    mechanism: str = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(..., min_length=1)
    calculation_vs_guard_distinction: str = Field(..., min_length=1)

    @field_validator(
        "file_path",
        "class_name",
        "method_name",
        "defective_statement",
        "mechanism",
        "calculation_vs_guard_distinction",
        mode="before",
    )
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("supporting_evidence", mode="before")
    @classmethod
    def _val_evidence(cls, v: Any) -> List[str]:
        cleaned = _ensure_string_list(v, "stage_4_source_localization.supporting_evidence")
        if not cleaned:
            raise ValueError("Field 'stage_4_source_localization.supporting_evidence' must contain at least one grounded item.")
        return cleaned

    @field_validator("line_start", "line_end", mode="before")
    @classmethod
    def _val_line(cls, v: Any, info: Any) -> int:
        return _parse_strict_line_number(v, info.field_name)

    @model_validator(mode="after")
    def _check_line_order(self) -> "Stage4SourceLocalizationV22":
        if self.line_end < self.line_start:
            raise ValueError(f"Stage 4 line_end ({self.line_end}) cannot be less than line_start ({self.line_start}).")
        return self


class Stage5AlternativeHypothesisV22(BaseModel):
    """Stage 5 disciplined hypothesis evaluation separating support, contradiction, and gaps."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str = Field(..., min_length=1)
    hypothesis: str = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(default_factory=list)
    contradicting_evidence: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    status: Literal["supported", "rejected", "unresolved"]
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("hypothesis_id", "hypothesis", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("supporting_evidence", "contradicting_evidence", "missing_evidence", mode="before")
    @classmethod
    def _val_lists(cls, v: Any, info: Any) -> List[str]:
        return _ensure_string_list(v, info.field_name)

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class PrimaryDiagnosisV22(BaseModel):
    """Stage 6 explicit structured primary diagnosis matching Stage 4 coordinate precision."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(..., min_length=1)
    class_name: str = Field(..., min_length=1)
    method_name: str = Field(..., min_length=1)
    line_start: int
    line_end: int
    defective_statement: str = Field(..., min_length=1)
    mechanism: str = Field(..., min_length=1)
    explanation: str = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(..., min_length=1)

    @field_validator(
        "file_path",
        "class_name",
        "method_name",
        "defective_statement",
        "mechanism",
        "explanation",
        mode="before",
    )
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        txt = _ensure_non_empty_text(v, info.field_name)
        return _ensure_no_stage_deference(txt, f"primary_diagnosis.{info.field_name}")

    @field_validator("line_start", "line_end", mode="before")
    @classmethod
    def _val_line(cls, v: Any, info: Any) -> int:
        return _parse_strict_line_number(v, info.field_name)

    @field_validator("supporting_evidence", mode="before")
    @classmethod
    def _val_evidence(cls, v: Any) -> List[str]:
        cleaned = _ensure_string_list(v, "primary_diagnosis.supporting_evidence")
        if not cleaned:
            raise ValueError("Field 'primary_diagnosis.supporting_evidence' must contain at least one grounded item.")
        for item in cleaned:
            _ensure_no_stage_deference(item, "primary_diagnosis.supporting_evidence")
        return cleaned

    @model_validator(mode="after")
    def _check_line_order(self) -> "PrimaryDiagnosisV22":
        if self.line_end < self.line_start:
            raise ValueError(
                f"Primary diagnosis line_end ({self.line_end}) cannot be less than line_start ({self.line_start})."
            )
        return self


class FinalDiagnosisV22(BaseModel):
    """Stage 6 self-contained diagnosis and falsification summary consistent with Stages 1-5."""

    model_config = ConfigDict(extra="forbid")

    observed_facts: List[ObservedFactItem] = Field(..., min_length=1)
    data_flow_analysis: List[DataFlowStep] = Field(..., min_length=1)
    primary_hypothesis_id: str = Field(..., min_length=1)
    compatible_hypothesis_ids: List[str] = Field(default_factory=list)
    compatibility_rationale: Optional[str] = None
    primary_diagnosis: PrimaryDiagnosisV22
    business_contract_analysis: BusinessContractAnalysis
    contradicting_evidence: List[str] = Field(default_factory=list)
    rejected_hypothesis_ids: List[str] = Field(default_factory=list)
    rejection_reasons: Dict[str, str] = Field(default_factory=dict)
    unresolved_hypothesis_ids: List[str] = Field(default_factory=list)
    additional_evidence_needed: Dict[str, List[str]] = Field(default_factory=dict)
    confidence: float = Field(..., ge=0.0, le=1.0)
    decision: DiagnosticDecision

    @field_validator("primary_hypothesis_id", mode="before")
    @classmethod
    def _val_prim_id(cls, v: Any) -> str:
        return _ensure_non_empty_text(v, "primary_hypothesis_id")

    @field_validator("compatibility_rationale", mode="before")
    @classmethod
    def _val_compat_rat(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        cleaned = _ensure_non_empty_text(v, "final_diagnosis.compatibility_rationale")
        return _ensure_no_stage_deference(cleaned, "final_diagnosis.compatibility_rationale")

    @field_validator(
        "compatible_hypothesis_ids",
        "contradicting_evidence",
        "rejected_hypothesis_ids",
        "unresolved_hypothesis_ids",
        mode="before",
    )
    @classmethod
    def _val_str_lists(cls, v: Any, info: Any) -> List[str]:
        cleaned = _ensure_string_list(v, info.field_name)
        if info.field_name == "contradicting_evidence":
            for item in cleaned:
                _ensure_no_stage_deference(item, "final_diagnosis.contradicting_evidence")
        return cleaned

    @field_validator("rejection_reasons", mode="before")
    @classmethod
    def _val_reasons(cls, v: Any) -> Dict[str, str]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("Field 'rejection_reasons' must be an object mapping hypothesis_id to reason text.")
        out: Dict[str, str] = {}
        for k, val in v.items():
            key_clean = _ensure_non_empty_text(k, "rejection_reasons.key")
            val_clean = _ensure_no_stage_deference(
                _ensure_non_empty_text(val, f"rejection_reasons[{key_clean}]"),
                f"rejection_reasons[{key_clean}]",
            )
            out[key_clean] = val_clean
        return out

    @field_validator("additional_evidence_needed", mode="before")
    @classmethod
    def _val_needed(cls, v: Any) -> Dict[str, List[str]]:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("Field 'additional_evidence_needed' must be an object mapping hypothesis_id to list of needed evidence strings.")
        out: Dict[str, List[str]] = {}
        for k, val in v.items():
            key_clean = _ensure_non_empty_text(k, "additional_evidence_needed.key")
            cleaned_list = _ensure_string_list(val, f"additional_evidence_needed[{key_clean}]")
            for item in cleaned_list:
                _ensure_no_stage_deference(item, f"final_diagnosis.additional_evidence_needed[{key_clean}]")
            out[key_clean] = cleaned_list
        return out

    @model_validator(mode="after")
    def _check_final_diagnosis_no_deference(self) -> "FinalDiagnosisV22":
        for idx, fact in enumerate(self.observed_facts):
            _ensure_no_stage_deference(fact.fact, f"final_diagnosis.observed_facts[{idx}].fact")
            _ensure_no_stage_deference(fact.source_reference, f"final_diagnosis.observed_facts[{idx}].source_reference")
        for idx, step in enumerate(self.data_flow_analysis):
            _ensure_no_stage_deference(step.origin, f"final_diagnosis.data_flow_analysis[{idx}].origin")
            _ensure_no_stage_deference(step.transformation, f"final_diagnosis.data_flow_analysis[{idx}].transformation")
            _ensure_no_stage_deference(step.destination, f"final_diagnosis.data_flow_analysis[{idx}].destination")
        bc = self.business_contract_analysis
        _ensure_no_stage_deference(bc.expected_behavior, "final_diagnosis.business_contract_analysis.expected_behavior")
        _ensure_no_stage_deference(bc.observed_behavior, "final_diagnosis.business_contract_analysis.observed_behavior")
        _ensure_no_stage_deference(bc.violated_invariant, "final_diagnosis.business_contract_analysis.violated_invariant")
        return self

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class DiagnosticContractV22(BaseModel):
    """Complete v2.2-diagnostic-contract schema aligning localization, arithmetic, and falsification."""

    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["v2.2-diagnostic-contract"] = CONTRACT_VERSION_V22
    stage_1_observed_facts: List[StageObservedFact] = Field(..., min_length=1)
    stage_2_business_contract: StageBusinessContract
    stage_3_arithmetic_verification: Stage3ArithmeticVerificationV22
    stage_4_source_localization: Stage4SourceLocalizationV22
    stage_5_alternative_hypotheses: List[Stage5AlternativeHypothesisV22] = Field(..., min_length=3)
    final_diagnosis: FinalDiagnosisV22

    @model_validator(mode="after")
    def _check_unique_hypothesis_ids(self) -> "DiagnosticContractV22":
        seen = set()
        for h in self.stage_5_alternative_hypotheses:
            norm = h.hypothesis_id.strip().lower()
            if norm in seen:
                raise ValueError(f"Duplicate hypothesis_id in stage_5_alternative_hypotheses: '{h.hypothesis_id}'.")
            seen.add(norm)
        return self


class DiagnosticContractV22ParseResult(BaseModel):
    """Typed parse result for v2.2-diagnostic-contract preserving raw output for auditability."""

    success: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    parsed: Optional[DiagnosticContractV22] = None
    raw_json_obj: Optional[Dict[str, Any]] = None


_REQUIRED_V22_KEYS: Tuple[str, ...] = (
    "stage_1_observed_facts",
    "stage_2_business_contract",
    "stage_3_arithmetic_verification",
    "stage_4_source_localization",
    "stage_5_alternative_hypotheses",
    "final_diagnosis",
)


def _find_invalid_v22_confidence(data: Dict[str, Any]) -> Optional[str]:
    checks: List[Tuple[str, Any]] = []
    for idx, item in enumerate(data.get("stage_1_observed_facts") or []):
        if isinstance(item, dict) and "confidence" in item:
            checks.append((f"stage_1_observed_facts[{idx}].confidence", item.get("confidence")))
    for idx, item in enumerate(data.get("stage_5_alternative_hypotheses") or []):
        if isinstance(item, dict) and "confidence" in item:
            checks.append((f"stage_5_alternative_hypotheses[{idx}].confidence", item.get("confidence")))
    fd = data.get("final_diagnosis")
    if isinstance(fd, dict):
        if "confidence" in fd:
            checks.append(("final_diagnosis.confidence", fd.get("confidence")))
        for idx, item in enumerate(fd.get("observed_facts") or []):
            if isinstance(item, dict) and "confidence" in item:
                checks.append((f"final_diagnosis.observed_facts[{idx}].confidence", item.get("confidence")))

    for path, val in checks:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return f"Invalid confidence type at '{path}': expected float in [0.0, 1.0], got {type(val).__name__}."
        num = float(val)
        if math.isnan(num) or math.isinf(num) or num < 0.0 or num > 1.0:
            return f"Confidence out of range at '{path}': expected [0.0, 1.0], got {val!r}."
    return None


class DiagnosticContractV22Parser:
    """Strict non-coercing parser for v2.2-diagnostic-contract payloads."""

    @classmethod
    def parse(
        cls,
        raw_content: Optional[str] = None,
        structured_data: Optional[Dict[str, Any]] = None,
    ) -> DiagnosticContractV22ParseResult:
        if raw_content and _DIFF_HEADER_RE.search(raw_content):
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message="Model output contains unified diff headers; patches are forbidden.",
            )

        data: Optional[Dict[str, Any]] = None
        if isinstance(structured_data, dict) and "raw_json" not in structured_data:
            data = structured_data
        elif raw_content is not None:
            stripped = raw_content.strip()
            if not stripped:
                return DiagnosticContractV22ParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message="Model returned an empty response.",
                )
            cleaned = StructuredResponseParser._strip_markdown_fences(stripped)
            try:
                loaded = json.loads(cleaned)
                if isinstance(loaded, dict):
                    data = loaded
                else:
                    return DiagnosticContractV22ParseResult(
                        success=False,
                        error_code="MALFORMED_JSON",
                        error_message=f"Expected a JSON object, got {type(loaded).__name__}.",
                    )
            except json.JSONDecodeError as exc:
                return DiagnosticContractV22ParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message=f"Invalid JSON: {exc}",
                )
        else:
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="MALFORMED_JSON",
                error_message="No raw content or structured JSON object provided.",
            )

        forbidden_present = sorted(set(data.keys()) & FORBIDDEN_PATCH_TOP_LEVEL_KEYS)
        if forbidden_present:
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=f"Forbidden patch/edit fields present: {forbidden_present}",
                raw_json_obj=data,
            )

        diff_err = _contains_forbidden_diff_text(data)
        if diff_err:
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=diff_err,
                raw_json_obj=data,
            )

        missing = [k for k in _REQUIRED_V22_KEYS if k not in data]
        if missing:
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="MISSING_REQUIRED_FIELDS",
                error_message=f"Missing required stage(s): {missing}",
                raw_json_obj=data,
            )

        conf_err = _find_invalid_v22_confidence(data)
        if conf_err:
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code="INVALID_CONFIDENCE",
                error_message=conf_err,
                raw_json_obj=data,
            )

        try:
            parsed = DiagnosticContractV22.model_validate(data)
        except ValidationError as exc:
            err_msg = str(exc)
            low = err_msg.lower()
            if "independently state concrete details rather than deferring" in low:
                code = "STAGE_DEFERENCE_FORBIDDEN"
            elif "line number field" in low or "line_end" in low:
                code = "INVALID_LINE_NUMBERS"
            elif "stage_3_arithmetic_verification" in low and ("arithmetic field" in low or "boolean field" in low):
                code = "INVALID_ARITHMETIC_FIELDS"
            elif "stage_5_alternative_hypotheses" in low and ("at least 3" in low or "duplicate hypothesis_id" in low):
                code = "INSUFFICIENT_ALTERNATIVE_HYPOTHESES"
            elif "confidence" in low:
                code = "INVALID_CONFIDENCE"
            elif "field required" in low or "missing" in low:
                code = "MISSING_REQUIRED_FIELDS"
            elif "extra inputs are not permitted" in low:
                code = "UNEXPECTED_EXTRA_FIELDS"
            else:
                code = "SCHEMA_VALIDATION_FAILED"
            return DiagnosticContractV22ParseResult(
                success=False,
                error_code=code,
                error_message=err_msg[:800],
                raw_json_obj=data,
            )

        return DiagnosticContractV22ParseResult(success=True, parsed=parsed, raw_json_obj=data)
