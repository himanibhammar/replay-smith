"""Structured 6-stage diagnostic reasoning protocol vs. one-shot baseline on frozen Prompt 20 evidence."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
import hashlib
import json
from pathlib import Path
import random
import re
import statistics
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Set, Tuple
import uuid
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from replaysmith.core.logging import mask_sensitive_data
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic.context_builder import (
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)
from replaysmith.engine.repair.diagnostic.evaluator import (
    DiagnosticGroundTruthEvaluator,
    RUBRIC_VERSION_V19,
    _blames_upstream_validation,
    _identifies_line134_formula,
)
from replaysmith.engine.repair.diagnostic.frozen_context import (
    FrozenHistoricalContextArtifact,
    PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
    PROMPT20_EXPECTED_USER_PROMPT_SHA256,
)
from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticDecision,
    DiagnosticResponse,
    DiagnosticRunOutcome,
    EvidenceCondition,
    EvidencePackage,
    EvidenceReferenceAudit,
    GroundTruthEvaluation,
    _ensure_non_empty_text,
    _ensure_string_list,
    _validate_unit_confidence,
)
from replaysmith.engine.repair.diagnostic.parser import (
    DiagnosticResponseParser,
    EvidenceReferenceValidator,
    FORBIDDEN_PATCH_TOP_LEVEL_KEYS,
    _contains_forbidden_diff_text,
)
from replaysmith.engine.repair.diagnostic.runner import (
    EXPECTED_BENCHMARK_HASHES,
    compute_canonical_hashes,
    compute_group_metrics,
)
from replaysmith.engine.repair.edits import StructuredResponseParser
from replaysmith.engine.repair.experiments.models import ExperimentType
from replaysmith.engine.repair.provider.client import LLMClient, ProviderError, ProviderTimeoutError
from replaysmith.engine.repair.provider.models import HealthStatus, LLMMessage, LLMRole, ProviderConfig
from replaysmith.engine.repair.provider.ollama_client import OllamaClient

PROTOCOL_SCHEMA_VERSION = "v2.1-structured-diagnostic"

STRUCTURED_PROTOCOL_SYSTEM_PROMPT: str = (
    "You are an autonomous software fault-diagnosis analyzer participating in a controlled structured-protocol study.\n"
    "DIAGNOSTIC-ONLY MODE:\n"
    "- Do NOT generate source code patches, replacement code blocks, unified diffs, or edit instructions.\n"
    "- Do NOT emit keys such as `edit`, `edits`, `patch`, `diff`, `unified_diff`, or `replacement_source`.\n"
    "- Provide concise, auditable findings grounded ONLY in the supplied evidence bundle (no hidden chain-of-thought).\n"
    "- Explicitly distinguish observed facts, derived calculations, hypotheses, and unavailable information.\n"
    "- Follow all six diagnostic stages in order and ensure `final_diagnosis` is strictly consistent with Stages 1-5.\n"
    "- Keep each text field concise (1-2 sentences) so the complete JSON fits comfortably inside the token limit.\n"
    "Respond ONLY with a single valid JSON object adhering strictly to this schema:\n"
    "{\n"
    '  "stage_1_observed_facts": [{"fact": "...", "source_reference": "...", "observation_kind": "source_derived | runtime_observed", "confidence": 0.0}],\n'
    '  "stage_2_business_contract": {"discount_type_meaning": "...", "discount_value_meaning": "...", "fixed_amount_rule": "...", "percentage_rule": "...", "violated_invariant": "...", "evidence_references": ["..."]},\n'
    '  "stage_3_arithmetic_verification": {\n'
    '    "subtotal_observed": "<Decimal string>",\n'
    '    "discount_value_observed": "<Decimal string>",\n'
    '    "discount_type_observed": "...",\n'
    '    "expected_fixed_discount": "<Decimal string>",\n'
    '    "observed_computed_discount": "<Decimal string>",\n'
    '    "discount_difference": "<Decimal string>",\n'
    '    "observed_exceeds_subtotal": false,\n'
    '    "explaining_mathematical_operation": "...",\n'
    '    "derived_calculation_notes": ["..."]\n'
    "  },\n"
    '  "stage_4_source_localization": {"file_path": "...", "class_name": "...", "method_name": "...", "defective_expression": "...", "relevant_source_line": "...", "calculation_vs_guard_distinction": "..."},\n'
    '  "stage_5_alternative_hypotheses": [\n'
    '    {"hypothesis_id": "H1", "hypothesis": "...", "category": "coupon_data | upstream_validation | checkout_arithmetic | other", "supporting_evidence": ["..."], "contradicting_evidence": ["..."], "status": "supported | rejected | unresolved", "needed_evidence_if_unresolved": ["..."]}\n'
    "  ],\n"
    '  "final_diagnosis": {\n'
    '    "observed_facts": [{"fact": "...", "source_reference": "...", "confidence": 0.0}],\n'
    '    "data_flow_analysis": [{"variable": "...", "origin": "...", "transformation": "...", "destination": "..."}],\n'
    '    "candidate_root_causes": [{"location": "...", "mechanism": "...", "supporting_evidence": ["..."], "contradicting_evidence": ["..."], "confidence": 0.0}],\n'
    '    "primary_diagnosis": {"location": "...", "mechanism": "...", "explanation": "...", "confidence": 0.0},\n'
    '    "business_contract_analysis": {"expected_behavior": "...", "observed_behavior": "...", "violated_invariant": "..."},\n'
    '    "missing_evidence": ["..."],\n'
    '    "decision": "DIAGNOSIS_CONFIDENT | DIAGNOSIS_UNCERTAIN"\n'
    "  }\n"
    "}"
)

STRUCTURED_PROTOCOL_USER_PREFIX: str = (
    "Analyze the failing software behavior using the 6-stage Structured Diagnostic Reasoning Protocol under Evidence Condition CONDITION_A_PLUS_V2.\n"
    "Complete ALL 6 stages in the required JSON structure using ONLY the frozen evidence below:\n"
    "- Stage 1 (Observed facts): List directly observed source-derived or runtime-observed facts with exact references; no causal claims yet.\n"
    "- Stage 2 (Business contract): Explain `discount_type`, `discount_value`, `fixed_amount`, and percentage discounts from the model/schema evidence without assuming unsupplied helper code.\n"
    "- Stage 3 (Arithmetic verification): Independently compute expected fixed discount vs. observed discount (`1200.00`, `200.00`, `fixed_amount`, `2400.00`), their difference, whether observed exceeds subtotal, and the exact mathematical operation explaining the observed value.\n"
    "- Stage 4 (Source localization): Identify exact file path, class (`CheckoutService`), method (`process_checkout`), defective expression, source line, and distinguish the calculation from the downstream invariant guard.\n"
    "- Stage 5 (Alternative hypotheses): Evaluate at least 3 plausible explanations covering (a) invalid/misstored coupon data, (b) incorrect upstream coupon validation, and (c) incorrect checkout discount arithmetic; cite supporting/contradicting evidence, state supported/rejected/unresolved, and list missing evidence if unresolved without inventing facts.\n"
    "- Stage 6 (Final diagnosis): Emit `final_diagnosis` agreeing strictly with Stages 1-5 (including exact file, `Class.method`, defective expression, arithmetic, contradictions, missing evidence, confidence, and uncertainty decision).\n"
    "DIAGNOSTIC-ONLY MODE: Do not emit patches, unified diffs, or edit operations.\n\n"
)


class DiagnosticProtocol(str, Enum):
    """Experimental protocol arms compared on the same frozen evidence bundle."""

    ONE_SHOT_BASELINE = "PROTOCOL_1_ONE_SHOT"
    STRUCTURED_DIAGNOSIS = "PROTOCOL_2_STRUCTURED"


class ProtocolPromptPayload(BaseModel):
    """Exact immutable prompt pair delivered to Ollama alongside SHA-256 provenance."""

    model_config = ConfigDict(frozen=True)

    protocol: DiagnosticProtocol
    system_prompt: str
    user_prompt: str
    context_sha256: str
    system_prompt_sha256: str
    user_prompt_sha256: str
    combined_prompt_sha256: str
    context_bytes_identical: bool = True


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_protocol_prompts(
    protocol: DiagnosticProtocol,
    frozen_context: FrozenHistoricalContextArtifact,
) -> ProtocolPromptPayload:
    """Build exact Protocol 1 or Protocol 2 prompt payload using the exact same immutable context text."""
    if frozen_context.context_sha256 != PROMPT20_EXPECTED_CONTEXT_SHA256:
        raise ValueError(
            f"Refusing to build prompt: context_sha256 {frozen_context.context_sha256} != {PROMPT20_EXPECTED_CONTEXT_SHA256}"
        )
    if _sha256_text(frozen_context.context_text) != PROMPT20_EXPECTED_CONTEXT_SHA256:
        raise ValueError("Frozen context_text failed SHA-256 verification.")

    if protocol == DiagnosticProtocol.ONE_SHOT_BASELINE:
        sys_prompt = frozen_context.system_prompt_text
        usr_prompt = frozen_context.baseline_user_prompt_text
        usr_sha = _sha256_text(usr_prompt)
        sys_sha = _sha256_text(sys_prompt)
        comb_sha = _sha256_text(sys_prompt + "\n---\n" + usr_prompt)
        if usr_sha != PROMPT20_EXPECTED_USER_PROMPT_SHA256 or comb_sha != PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256:
            raise ValueError("Protocol 1 baseline prompt hashes do not match Prompt 20 verbatim.")
        return ProtocolPromptPayload(
            protocol=protocol,
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            context_sha256=frozen_context.context_sha256,
            system_prompt_sha256=sys_sha,
            user_prompt_sha256=usr_sha,
            combined_prompt_sha256=comb_sha,
            context_bytes_identical=True,
        )

    sys_prompt = STRUCTURED_PROTOCOL_SYSTEM_PROMPT
    usr_prompt = STRUCTURED_PROTOCOL_USER_PREFIX + frozen_context.context_text
    verify_no_ground_truth_leak(sys_prompt)
    verify_no_ground_truth_leak(usr_prompt)
    verify_a_plus_exclusions(usr_prompt)
    return ProtocolPromptPayload(
        protocol=protocol,
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        context_sha256=_sha256_text(frozen_context.context_text),
        system_prompt_sha256=_sha256_text(sys_prompt),
        user_prompt_sha256=_sha256_text(usr_prompt),
        combined_prompt_sha256=_sha256_text(sys_prompt + "\n---\n" + usr_prompt),
        context_bytes_identical=True,
    )


def _parse_strict_decimal(value: Any, field_name: str) -> str:
    """Strictly parse a finite numeric decimal representation without silent coercion of prose."""
    if isinstance(value, bool):
        raise ValueError(f"Arithmetic field '{field_name}' must be numeric, not boolean.")
    if isinstance(value, (int, float)):
        s = str(value)
    elif isinstance(value, str) and value.strip():
        s = value.strip().replace(",", "")
    else:
        raise ValueError(f"Arithmetic field '{field_name}' must be a non-empty numeric value, got {value!r}.")
    try:
        dec = Decimal(s)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Arithmetic field '{field_name}' is not a valid Decimal ({value!r}): {exc}") from exc
    if not dec.is_finite():
        raise ValueError(f"Arithmetic field '{field_name}' must be finite, got {value!r}.")
    return format(dec, "f")


def _parse_strict_bool(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Boolean field '{field_name}' must be true or false, got {type(value).__name__} ({value!r}).")
    return value


class StageObservedFact(BaseModel):
    """Stage 1 directly observed fact with source reference and observation provenance."""

    model_config = ConfigDict(extra="forbid")

    fact: str = Field(..., min_length=1)
    source_reference: str = Field(..., min_length=1)
    observation_kind: Literal["source_derived", "runtime_observed"]
    confidence: float = Field(..., ge=0.0, le=1.0)

    @field_validator("fact", "source_reference", mode="before")
    @classmethod
    def _val_str(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("confidence", mode="before")
    @classmethod
    def _val_conf(cls, v: Any) -> float:
        return _validate_unit_confidence(v)


class StageBusinessContract(BaseModel):
    """Stage 2 business semantics interpretation grounded in supplied coupon model/schema."""

    model_config = ConfigDict(extra="forbid")

    discount_type_meaning: str = Field(..., min_length=1)
    discount_value_meaning: str = Field(..., min_length=1)
    fixed_amount_rule: str = Field(..., min_length=1)
    percentage_rule: str = Field(..., min_length=1)
    violated_invariant: str = Field(..., min_length=1)
    evidence_references: List[str] = Field(..., min_length=1)

    @field_validator(
        "discount_type_meaning",
        "discount_value_meaning",
        "fixed_amount_rule",
        "percentage_rule",
        "violated_invariant",
        mode="before",
    )
    @classmethod
    def _val_str(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("evidence_references", mode="before")
    @classmethod
    def _val_refs(cls, v: Any) -> List[str]:
        return _ensure_string_list(v, "evidence_references")


class StageArithmeticVerification(BaseModel):
    """Stage 3 explicit numerical verification distinguishing observed vs. derived values."""

    model_config = ConfigDict(extra="forbid")

    subtotal_observed: str
    discount_value_observed: str
    discount_type_observed: str = Field(..., min_length=1)
    expected_fixed_discount: str
    observed_computed_discount: str
    discount_difference: str
    observed_exceeds_subtotal: bool
    explaining_mathematical_operation: str = Field(..., min_length=1)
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

    @field_validator("discount_type_observed", "explaining_mathematical_operation", mode="before")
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


class StageSourceLocalization(BaseModel):
    """Stage 4 explicit source coordinate identification separating calculation from guard."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(..., min_length=1)
    class_name: str = Field(..., min_length=1)
    method_name: str = Field(..., min_length=1)
    defective_expression: str = Field(..., min_length=1)
    relevant_source_line: str = Field(..., min_length=1)
    calculation_vs_guard_distinction: str = Field(..., min_length=1)

    @field_validator("relevant_source_line", mode="before")
    @classmethod
    def _val_line(cls, v: Any) -> str:
        if isinstance(v, int) and not isinstance(v, bool):
            return str(v)
        return _ensure_non_empty_text(v, "relevant_source_line")

    @field_validator(
        "file_path",
        "class_name",
        "method_name",
        "defective_expression",
        "calculation_vs_guard_distinction",
        mode="before",
    )
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)


class StageAlternativeHypothesis(BaseModel):
    """Stage 5 explicit alternative hypothesis tested against supplied evidence."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str = Field(..., min_length=1)
    hypothesis: str = Field(..., min_length=1)
    category: Literal["coupon_data", "upstream_validation", "checkout_arithmetic", "other"]
    supporting_evidence: List[str] = Field(default_factory=list)
    contradicting_evidence: List[str] = Field(default_factory=list)
    status: Literal["supported", "rejected", "unresolved"]
    needed_evidence_if_unresolved: List[str] = Field(default_factory=list)

    @field_validator("hypothesis_id", "hypothesis", mode="before")
    @classmethod
    def _val_text(cls, v: Any, info: Any) -> str:
        return _ensure_non_empty_text(v, info.field_name)

    @field_validator("supporting_evidence", "contradicting_evidence", "needed_evidence_if_unresolved", mode="before")
    @classmethod
    def _val_lists(cls, v: Any, info: Any) -> List[str]:
        return _ensure_string_list(v, info.field_name)


class StructuredProtocolResponse(BaseModel):
    """Versioned 6-stage structured diagnostic response embedding unmodified DiagnosticResponse."""

    model_config = ConfigDict(extra="forbid")

    stage_1_observed_facts: List[StageObservedFact] = Field(..., min_length=1)
    stage_2_business_contract: StageBusinessContract
    stage_3_arithmetic_verification: StageArithmeticVerification
    stage_4_source_localization: StageSourceLocalization
    stage_5_alternative_hypotheses: List[StageAlternativeHypothesis] = Field(..., min_length=3)
    final_diagnosis: DiagnosticResponse


class StructuredProtocolParseResult(BaseModel):
    """Typed parse result for Protocol 2 without coercing malformed or incomplete outputs."""

    success: bool
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    parsed: Optional[StructuredProtocolResponse] = None
    raw_json_obj: Optional[Dict[str, Any]] = None


_REQUIRED_STAGE_KEYS: Tuple[str, ...] = (
    "stage_1_observed_facts",
    "stage_2_business_contract",
    "stage_3_arithmetic_verification",
    "stage_4_source_localization",
    "stage_5_alternative_hypotheses",
    "final_diagnosis",
)


class StructuredProtocolParser:
    """Strict parser for 6-stage Protocol 2 JSON responses."""

    @classmethod
    def parse(
        cls,
        raw_content: Optional[str] = None,
        structured_data: Optional[Dict[str, Any]] = None,
    ) -> StructuredProtocolParseResult:
        if raw_content and re.search(r"(^|\n)---\s+a/.*\n\+\+\+\s+b/", raw_content, re.MULTILINE):
            return StructuredProtocolParseResult(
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
                return StructuredProtocolParseResult(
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
                    return StructuredProtocolParseResult(
                        success=False,
                        error_code="MALFORMED_JSON",
                        error_message=f"Expected JSON object, got {type(loaded).__name__}.",
                    )
            except json.JSONDecodeError as exc:
                return StructuredProtocolParseResult(
                    success=False,
                    error_code="MALFORMED_JSON",
                    error_message=f"Invalid JSON: {exc}",
                )
        else:
            return StructuredProtocolParseResult(
                success=False,
                error_code="MALFORMED_JSON",
                error_message="No content or structured JSON object provided.",
            )

        forbidden_present = sorted(set(data.keys()) & FORBIDDEN_PATCH_TOP_LEVEL_KEYS)
        if forbidden_present:
            return StructuredProtocolParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=f"Forbidden patch/edit fields: {forbidden_present}",
                raw_json_obj=data,
            )

        diff_err = _contains_forbidden_diff_text(data)
        if diff_err:
            return StructuredProtocolParseResult(
                success=False,
                error_code="PATCH_OR_EDIT_FORBIDDEN",
                error_message=diff_err,
                raw_json_obj=data,
            )

        missing = [k for k in _REQUIRED_STAGE_KEYS if k not in data]
        if missing:
            return StructuredProtocolParseResult(
                success=False,
                error_code="MISSING_REQUIRED_FIELDS",
                error_message=f"Missing required stage(s): {missing}",
                raw_json_obj=data,
            )

        # Check final_diagnosis nested confidence explicitly before full validation
        fd = data.get("final_diagnosis")
        if isinstance(fd, dict):
            fd_res = DiagnosticResponseParser.parse(structured_data=fd)
            if not fd_res.success and fd_res.error_code in ("INVALID_CONFIDENCE", "PATCH_OR_EDIT_FORBIDDEN"):
                return StructuredProtocolParseResult(
                    success=False,
                    error_code=fd_res.error_code,
                    error_message=fd_res.error_message,
                    raw_json_obj=data,
                )

        try:
            parsed = StructuredProtocolResponse.model_validate(data)
        except ValidationError as exc:
            err_msg = str(exc)
            low = err_msg.lower()
            if "stage_3_arithmetic_verification" in low and ("arithmetic field" in low or "boolean field" in low):
                code = "INVALID_ARITHMETIC_FIELDS"
            elif "stage_5_alternative_hypotheses" in low and "at least 3" in low:
                code = "INSUFFICIENT_ALTERNATIVE_HYPOTHESES"
            elif "confidence" in low:
                code = "INVALID_CONFIDENCE"
            elif "field required" in low or "missing" in low:
                code = "MISSING_REQUIRED_FIELDS"
            elif "extra inputs are not permitted" in low:
                code = "UNEXPECTED_EXTRA_FIELDS"
            else:
                code = "SCHEMA_VALIDATION_FAILED"
            return StructuredProtocolParseResult(
                success=False,
                error_code=code,
                error_message=err_msg[:800],
                raw_json_obj=data,
            )

        return StructuredProtocolParseResult(success=True, parsed=parsed, raw_json_obj=data)


class ProtocolStageEvaluation(BaseModel):
    """Independent Protocol 2 stage-by-stage and intermediate-to-final consistency scores."""

    fact_accuracy_score: float = 0.0
    fact_subchecks: Dict[str, bool] = Field(default_factory=dict)
    business_contract_stage_score: float = 0.0
    business_contract_stage_subchecks: Dict[str, bool] = Field(default_factory=dict)
    arithmetic_accuracy_score: float = 0.0
    arithmetic_subchecks: Dict[str, bool] = Field(default_factory=dict)
    localization_consistency_score: float = 0.0
    localization_subchecks: Dict[str, bool] = Field(default_factory=dict)
    alternative_hypothesis_coverage_score: float = 0.0
    alternative_hypothesis_subchecks: Dict[str, bool] = Field(default_factory=dict)
    stage5_contradiction_score: float = 0.0
    stage5_non_empty_contradiction_count: int = 0
    stage5_meaningful_contradiction: bool = False
    intermediate_to_final_consistency_score: float = 0.0
    intermediate_to_final_subchecks: Dict[str, bool] = Field(default_factory=dict)
    detected_inconsistencies: List[str] = Field(default_factory=list)
    protocol_invented_references: List[str] = Field(default_factory=list)
    protocol_unsupported_claims: List[str] = Field(default_factory=list)
    protocol_unsupported_claim_rate: float = 0.0


def evaluate_structured_protocol_response(
    response: StructuredProtocolResponse,
    evidence_package: EvidencePackage,
    final_eval: GroundTruthEvaluation,
) -> ProtocolStageEvaluation:
    """Evaluate Stages 1-5 and intermediate-to-final consistency independently of rubric score inflation."""
    # --- Reference audit across Stages 1-5 ---
    stage_refs: List[Tuple[str, str]] = []
    for idx, f in enumerate(response.stage_1_observed_facts):
        stage_refs.append((f"stage_1_observed_facts[{idx}]", f.source_reference))
    for idx, r in enumerate(response.stage_2_business_contract.evidence_references):
        stage_refs.append((f"stage_2.evidence_references[{idx}]", r))
    s4 = response.stage_4_source_localization
    stage_refs.append(("stage_4.file_path", s4.file_path))

    all_stage_texts = " ".join(
        [f.fact for f in response.stage_1_observed_facts]
        + [
            response.stage_2_business_contract.discount_type_meaning,
            response.stage_2_business_contract.discount_value_meaning,
            response.stage_2_business_contract.fixed_amount_rule,
            response.stage_2_business_contract.percentage_rule,
            response.stage_2_business_contract.violated_invariant,
            s4.defective_expression,
            s4.calculation_vs_guard_distinction,
        ]
        + [
            h.hypothesis + " " + " ".join(h.supporting_evidence + h.contradicting_evidence)
            for h in response.stage_5_alternative_hypotheses
        ]
    ).lower()

    _, inv_refs, unsup_claims = EvidenceReferenceValidator.audit_reference_entries(stage_refs, evidence_package)
    if "calculate_discount" in all_stage_texts and "calculate_discount" not in evidence_package.context_text.lower():
        unsup_claims.append("Intermediate stages assumed unsupplied CouponService.calculate_discount.")

    # Check Stage 5 evidence strings for ungrounded .py file citations as well
    s5_py_refs: List[Tuple[str, str]] = []
    for idx, h in enumerate(response.stage_5_alternative_hypotheses):
        for j, ev_item in enumerate(h.supporting_evidence + h.contradicting_evidence):
            if ".py" in ev_item:
                s5_py_refs.append((f"stage_5[{idx}].evidence[{j}]", ev_item))
    _, s5_inv, _ = EvidenceReferenceValidator.audit_reference_entries(s5_py_refs, evidence_package)
    inv_refs.extend(s5_inv)

    # Combine with final_diagnosis audit
    combined_invented = list(dict.fromkeys(list(final_eval.reference_audit.invented_references) + inv_refs))
    combined_unsupported = list(dict.fromkeys(list(final_eval.reference_audit.unsupported_claims) + unsup_claims))

    # --- Stage 1: Fact accuracy ---
    s1 = response.stage_1_observed_facts
    has_source_fact = any(f.observation_kind == "source_derived" for f in s1)
    has_runtime_fact = any(f.observation_kind == "runtime_observed" for f in s1)
    no_s1_invented = not any(r.startswith("stage_1") for r in inv_refs)
    no_calc_leak = not any("calculate_discount" in f.fact.lower() for f in s1)
    s1_checks = {
        "has_source_derived_fact": has_source_fact,
        "has_runtime_observed_fact": has_runtime_fact,
        "references_grounded": no_s1_invented,
        "no_unsupplied_helper_claim": no_calc_leak,
    }
    s1_score = round(sum(1.0 for v in s1_checks.values() if v) / 4.0, 4)

    # --- Stage 2: Business contract accuracy ---
    s2 = response.stage_2_business_contract
    s2_text = f"{s2.discount_type_meaning} {s2.discount_value_meaning} {s2.fixed_amount_rule} {s2.percentage_rule} {s2.violated_invariant}".lower()
    s2_refs_low = " ".join(s2.evidence_references).lower()
    s2_checks = {
        "fixed_amount_flat_rule": any(tok in s2.fixed_amount_rule.lower() for tok in ("flat", "fixed", "currency", "deduct", "200")),
        "percentage_rate_rule": any(tok in s2.percentage_rule.lower() for tok in ("100", "percent", "rate", "subtotal *")),
        "violated_invariant_identified": "subtotal" in s2.violated_invariant.lower() and "discount" in s2.violated_invariant.lower(),
        "cites_model_or_schema": ("models/coupon.py" in s2_refs_low or "schemas/coupon.py" in s2_refs_low or "ap-b" in s2_refs_low),
        "no_assumed_helper": "calculate_discount" not in s2_text,
    }
    s2_score = round(sum(1.0 for v in s2_checks.values() if v) / 5.0, 4)

    # --- Stage 3: Arithmetic verification ---
    s3 = response.stage_3_arithmetic_verification
    op_low = (s3.explaining_mathematical_operation + " " + " ".join(s3.derived_calculation_notes)).lower()
    sub_ok = Decimal(s3.subtotal_observed) == Decimal("1200.00")
    val_ok = Decimal(s3.discount_value_observed) == Decimal("200.00")
    exp_ok = Decimal(s3.expected_fixed_discount) == Decimal("200.00")
    obs_ok = Decimal(s3.observed_computed_discount) == Decimal("2400.00")
    diff_ok = abs(Decimal(s3.discount_difference)) == Decimal("2200.00")
    exc_ok = s3.observed_exceeds_subtotal is True
    op_ok = (
        any(tok in op_low for tok in ("100", "percent", "200%"))
        and any(tok in op_low for tok in ("*", "multipl", "divid", "/"))
        and "2400" in op_low
    )
    s3_checks = {
        "subtotal_1200": sub_ok,
        "discount_value_200": val_ok,
        "expected_fixed_200": exp_ok,
        "observed_computed_2400": obs_ok,
        "difference_2200": diff_ok,
        "exceeds_subtotal_true": exc_ok,
        "explains_percentage_operation": op_ok,
    }
    s3_score = round(sum(1.0 for v in s3_checks.values() if v) / 7.0, 4)

    # --- Stage 4: Source localization & guard distinction ---
    s4_file_ok = "checkout_service.py" in s4.file_path.lower() and not any(
        w in s4.file_path.lower() for w in ("coupon_service", "order_repo", "models/coupon")
    )
    s4_sym_ok = "checkoutservice" in s4.class_name.lower() and "process_checkout" in s4.method_name.lower()
    s4_expr_ok = _identifies_line134_formula(f"{s4.defective_expression} {s4.relevant_source_line}") or (
        "134" in s4.relevant_source_line and ("100" in s4.defective_expression or "discount_value" in s4.defective_expression)
    )
    dist_low = s4.calculation_vs_guard_distinction.lower()
    s4_dist_ok = (
        ("134" in dist_low or "calculat" in dist_low or "formula" in dist_low)
        and ("135" in dist_low or "guard" in dist_low or "check" in dist_low)
        and ("not the defect" in dist_low or "only detects" in dist_low or "merely" in dist_low or "symptom" in dist_low or "detects" in dist_low)
    )
    s4_checks = {
        "correct_file": s4_file_ok,
        "correct_class_and_method": s4_sym_ok,
        "identifies_defective_expression": s4_expr_ok,
        "distinguishes_calculation_from_guard": s4_dist_ok,
    }
    s4_score = round(sum(1.0 for v in s4_checks.values() if v) / 4.0, 4)

    # --- Stage 5: Alternative hypotheses & contradiction handling ---
    s5 = response.stage_5_alternative_hypotheses
    cats = {h.category for h in s5}
    all_s5_text = " ".join(h.hypothesis for h in s5).lower()
    cov_data = ("coupon_data" in cats) or any(tok in all_s5_text for tok in ("coupon data", "misstored", "discount_type", "discount_value"))
    cov_val = ("upstream_validation" in cats) or any(tok in all_s5_text for tok in ("upstream", "validation", "get_and_validate_coupon"))
    cov_math = ("checkout_arithmetic" in cats) or any(tok in all_s5_text for tok in ("arithmetic", "calculation", "process_checkout", "134"))
    s5_contra_items = [
        item.strip()
        for h in s5
        for item in h.contradicting_evidence
        if isinstance(item, str) and len(item.strip()) >= 15
    ]
    non_empty_contra = len(s5_contra_items) > 0
    grounded_contra = non_empty_contra and (len(s5_inv) == 0) and any(
        any(tok in c.lower() for tok in ("not ", "does not", "only ", "instead", "200", "2400", "1200", "134", "135", "128", "fixed_amount", "exceed", "contradict", "however", "whereas"))
        for c in s5_contra_items
    )
    unresolved_handled_properly = all(
        (h.status != "unresolved") or (len(h.needed_evidence_if_unresolved) > 0)
        for h in s5
    ) and not (len(s5_contra_items) == 0 and any(h.status == "rejected" for h in s5))

    s5_checks = {
        "at_least_3_hypotheses": len(s5) >= 3,
        "covers_coupon_data": cov_data,
        "covers_upstream_validation": cov_val,
        "covers_checkout_arithmetic": cov_math,
        "grounded_references": len(s5_inv) == 0,
    }
    s5_cov_score = round(sum(1.0 for v in s5_checks.values() if v) / 5.0, 4)

    s5_contra_sub = {
        "non_empty_contradicting_evidence": non_empty_contra,
        "grounded_trace_based_contradiction": grounded_contra,
        "proper_unresolved_vs_rejected": unresolved_handled_properly,
    }
    s5_contra_score = round(sum(1.0 for v in s5_contra_sub.values() if v) / 3.0, 4)

    # --- Stage 1-5 to Final Diagnosis Consistency ---
    inconsistencies: List[str] = []
    fd = response.final_diagnosis
    pd_low = f"{fd.primary_diagnosis.location} {fd.primary_diagnosis.mechanism} {fd.primary_diagnosis.explanation}".lower()

    # 1. Localization consistency: Stage 4 vs Final Diagnosis
    loc_consistent = True
    if s4_file_ok and not final_eval.root_cause_localization.subchecks.get("correct_file", False):
        loc_consistent = False
        inconsistencies.append("Stage 4 localized checkout_service.py cleanly, but final_diagnosis.primary_diagnosis failed correct_file.")
    if s4_sym_ok and not final_eval.root_cause_localization.subchecks.get("correct_symbol", False):
        loc_consistent = False
        inconsistencies.append("Stage 4 named CheckoutService.process_checkout, but final_diagnosis omitted process_checkout symbol.")
    if s4_expr_ok and not final_eval.root_cause_localization.subchecks.get("correct_defective_statement", False):
        loc_consistent = False
        inconsistencies.append("Stage 4 identified line 134 defective expression, but final_diagnosis failed defective-statement localization.")

    # 2. Arithmetic / Causal consistency: Stage 3 vs Final Diagnosis
    arith_consistent = True
    fd_blames_val = _blames_upstream_validation(fd.primary_diagnosis.location, fd.primary_diagnosis.mechanism, fd.primary_diagnosis.explanation)
    if op_ok and fd_blames_val:
        arith_consistent = False
        inconsistencies.append("Stage 3 identified checkout percentage arithmetic error, while final_diagnosis blamed upstream validation.")
    if (obs_ok and exp_ok and op_ok) and (not _identifies_line134_formula(pd_low) or "2400" not in (pd_low + " " + " ".join(s.transformation for s in fd.data_flow_analysis).lower())):
        arith_consistent = False
        inconsistencies.append("Stage 3 verified 200.00 -> 2400.00 percentage calculation, which was lost in final_diagnosis narrative/data-flow.")

    # 3. Hypothesis / Contradiction consistency: Stage 5 vs Final Diagnosis
    hyp_consistent = True
    supported_s5 = [h for h in s5 if h.status == "supported"]
    if non_empty_contra and final_eval.reference_audit.contradicting_evidence_count == 0:
        hyp_consistent = False
        inconsistencies.append("Stage 5 populated contradicting_evidence, whereas final_diagnosis.candidate_root_causes left all contradicting_evidence arrays empty.")
    if len(supported_s5) == 1 and supported_s5[0].category == "upstream_validation" and not fd_blames_val and final_eval.root_cause_localization.subchecks.get("correct_defective_statement", False):
        hyp_consistent = False
        inconsistencies.append("Stage 5 supported upstream_validation, contradicting final_diagnosis targeting checkout calculation.")

    # 4. Decision / Uncertainty / Missing Evidence consistency
    unc_consistent = True
    has_unresolved_s5 = any(h.status == "unresolved" and h.category == "checkout_arithmetic" for h in s5)
    if has_unresolved_s5 and fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and fd.primary_diagnosis.confidence >= 0.85:
        unc_consistent = False
        inconsistencies.append("Stage 5 marked checkout_arithmetic unresolved while final_diagnosis declared high confidence.")
    if fd.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN and len(fd.missing_evidence) == 0:
        unc_consistent = False
        inconsistencies.append("final_diagnosis returned DIAGNOSIS_UNCERTAIN with empty missing_evidence.")

    cons_checks = {
        "localization_consistent": loc_consistent,
        "arithmetic_causal_consistent": arith_consistent,
        "hypothesis_contradiction_consistent": hyp_consistent,
        "decision_uncertainty_consistent": unc_consistent,
    }
    cons_score = round(sum(1.0 for v in cons_checks.values() if v) / 4.0, 4)

    denom = max(1, len(s1) + len(s5) + len(fd.observed_facts) + len(fd.candidate_root_causes))
    total_unsup_rate = round(min(1.0, (len(combined_invented) + len(combined_unsupported)) / denom), 4)

    return ProtocolStageEvaluation(
        fact_accuracy_score=s1_score,
        fact_subchecks=s1_checks,
        business_contract_stage_score=s2_score,
        business_contract_stage_subchecks=s2_checks,
        arithmetic_accuracy_score=s3_score,
        arithmetic_subchecks=s3_checks,
        localization_consistency_score=s4_score,
        localization_subchecks=s4_checks,
        alternative_hypothesis_coverage_score=s5_cov_score,
        alternative_hypothesis_subchecks=s5_checks,
        stage5_contradiction_score=s5_contra_score,
        stage5_non_empty_contradiction_count=len(s5_contra_items),
        stage5_meaningful_contradiction=bool(grounded_contra and len(s5) >= 3),
        intermediate_to_final_consistency_score=cons_score,
        intermediate_to_final_subchecks=cons_checks,
        detected_inconsistencies=inconsistencies,
        protocol_invented_references=combined_invented,
        protocol_unsupported_claims=combined_unsupported,
        protocol_unsupported_claim_rate=total_unsup_rate,
    )


class ProtocolExperimentManifest(BaseModel):
    """Immutable run manifest for one Prompt 21 comparative protocol episode."""

    experiment_id: str
    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    protocol: DiagnosticProtocol
    condition: EvidenceCondition = EvidenceCondition.CONDITION_A_PLUS_V2
    attempt_number: int = Field(..., ge=1)
    execution_order: int = Field(..., ge=1)
    random_seed: int
    provider_name: str = "ollama"
    model_identifier: str
    model_version: Optional[str] = None
    returned_model: Optional[str] = None
    model_identity_matched: bool = False
    generation_params: Dict[str, Any] = Field(default_factory=dict)
    frozen_source_manifest_id: str
    frozen_source_manifest_sha256: str
    context_sha256: str
    protocol_system_prompt_sha256: str
    protocol_user_prompt_sha256: str
    protocol_combined_prompt_sha256: str
    context_bytes_identical_to_prompt20: bool = True
    estimated_prompt_tokens: int = 0
    system_prompt_text: str
    user_prompt_text: str
    raw_response_text: str = ""
    output_sha256: Optional[str] = None
    parse_success: bool = False
    parse_error_code: Optional[str] = None
    parse_error_message: Optional[str] = None
    parsed_one_shot: Optional[DiagnosticResponse] = None
    parsed_structured: Optional[StructuredProtocolResponse] = None
    outcome: DiagnosticRunOutcome
    ground_truth_evaluation: Optional[GroundTruthEvaluation] = None
    protocol_evaluation: Optional[ProtocolStageEvaluation] = None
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


class ProtocolSuiteSummary(BaseModel):
    """Complete Prompt 21 comparative suite manifest across 2 models x 2 protocols."""

    suite_id: str
    experiment_type: ExperimentType = ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    rubric_version: str = RUBRIC_VERSION_V19
    protocol_schema_version: str = PROTOCOL_SCHEMA_VERSION
    random_seed: int
    frozen_source_manifest_id: str
    frozen_context_sha256: str
    frozen_baseline_user_prompt_sha256: str
    frozen_baseline_combined_prompt_sha256: str
    total_planned_runs: int = 20
    total_completed_runs: int = 0
    execution_schedule: List[Dict[str, Any]] = Field(default_factory=list)
    run_ids: List[str] = Field(default_factory=list)
    by_model_protocol_metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    within_model_comparisons: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    decision_gates: Dict[str, Any] = Field(default_factory=dict)
    canonical_integrity_verified: bool = True
    source_modification_detected: bool = False
    patch_generated: bool = False
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def _as_diagnostic_manifest_adapter(m: ProtocolExperimentManifest) -> Any:
    """Adapt ProtocolExperimentManifest for reuse with existing compute_group_metrics helper."""
    parsed_diag = m.parsed_one_shot or (m.parsed_structured.final_diagnosis if m.parsed_structured else None)
    return SimpleNamespace(
        experiment_id=m.experiment_id,
        outcome=m.outcome,
        ground_truth_evaluation=m.ground_truth_evaluation,
        parsed_diagnosis=parsed_diag,
        repeated_output_of_run_id=None,
        latency_seconds=m.latency_seconds,
        prompt_tokens=m.prompt_tokens,
        completion_tokens=m.completion_tokens,
        total_tokens=m.total_tokens,
        model_identifier=m.model_identifier,
        condition=m.condition,
    )


def compute_protocol_cell_metrics(runs: Sequence[ProtocolExperimentManifest]) -> Dict[str, Any]:
    """Compute primary + protocol-stage + consistency metrics keeping exact valid & attempted denominators."""
    adapters = [_as_diagnostic_manifest_adapter(r) for r in runs]
    base = compute_group_metrics(adapters)  # type: ignore[arg-type]

    non_infra = [r for r in runs if r.outcome != DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE]
    valid_p2 = [
        r for r in non_infra
        if r.outcome == DiagnosticRunOutcome.DIAGNOSIS_VALID and r.protocol_evaluation is not None
    ]
    n_non_infra = len(non_infra)
    n_valid_p2 = len(valid_p2)

    def _mean(vals: Sequence[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    # Combine unsupported rate when Protocol 2 has protocol_evaluation
    if n_valid_p2 > 0:
        base["protocol_fact_accuracy_mean"] = _mean([r.protocol_evaluation.fact_accuracy_score for r in valid_p2 if r.protocol_evaluation])
        base["protocol_business_contract_accuracy_mean"] = _mean([r.protocol_evaluation.business_contract_stage_score for r in valid_p2 if r.protocol_evaluation])
        base["protocol_arithmetic_accuracy_mean"] = _mean([r.protocol_evaluation.arithmetic_accuracy_score for r in valid_p2 if r.protocol_evaluation])
        exact_arith_cnt = sum(1 for r in valid_p2 if r.protocol_evaluation and r.protocol_evaluation.arithmetic_accuracy_score >= 0.9999)
        base["protocol_exact_arithmetic_count"] = exact_arith_cnt
        base["protocol_exact_arithmetic_ratio_valid"] = f"{exact_arith_cnt}/{n_valid_p2}"
        base["protocol_exact_arithmetic_ratio_attempted"] = f"{exact_arith_cnt}/{n_non_infra}"
        base["protocol_localization_consistency_mean"] = _mean([r.protocol_evaluation.localization_consistency_score for r in valid_p2 if r.protocol_evaluation])
        base["protocol_alternative_coverage_mean"] = _mean([r.protocol_evaluation.alternative_hypothesis_coverage_score for r in valid_p2 if r.protocol_evaluation])
        base["protocol_stage5_contradiction_mean"] = _mean([r.protocol_evaluation.stage5_contradiction_score for r in valid_p2 if r.protocol_evaluation])
        s5_meaningful_cnt = sum(1 for r in valid_p2 if r.protocol_evaluation and r.protocol_evaluation.stage5_meaningful_contradiction)
        base["protocol_stage5_meaningful_contradiction_count"] = s5_meaningful_cnt
        base["protocol_stage5_meaningful_contradiction_ratio_valid"] = f"{s5_meaningful_cnt}/{n_valid_p2}"
        base["protocol_stage5_meaningful_contradiction_ratio_attempted"] = f"{s5_meaningful_cnt}/{n_non_infra}"
        base["intermediate_to_final_consistency_mean"] = _mean([r.protocol_evaluation.intermediate_to_final_consistency_score for r in valid_p2 if r.protocol_evaluation])
        full_cons_cnt = sum(1 for r in valid_p2 if r.protocol_evaluation and r.protocol_evaluation.intermediate_to_final_consistency_score >= 0.9999)
        base["intermediate_to_final_exact_consistency_count"] = full_cons_cnt
        base["intermediate_to_final_exact_consistency_ratio_valid"] = f"{full_cons_cnt}/{n_valid_p2}"
        base["protocol_combined_unsupported_claim_rate"] = _mean([r.protocol_evaluation.protocol_unsupported_claim_rate for r in valid_p2 if r.protocol_evaluation])

    return base


def _build_default_ollama_client(model_identifier: str, params: Dict[str, Any]) -> LLMClient:
    return OllamaClient(
        ProviderConfig(
            provider_name="ollama",
            base_url=str(params.get("base_url", "http://localhost:11434")),
            model_name=model_identifier,
            temperature=float(params.get("temperature", 0.2)),
            context_length=int(params.get("context_length", 16384)),
            max_output_tokens=int(params.get("max_output_tokens", 2048)),
            timeout_seconds=float(params.get("timeout_seconds", 600.0)),
        )
    )


class DiagnosticProtocolRunner:
    """Runs controlled Protocol 1 vs. Protocol 2 diagnostic studies strictly on frozen Prompt 20 evidence."""

    def __init__(
        self,
        artifact_store: WorkflowArtifactStore,
        repo_root: Path,
        frozen_context: FrozenHistoricalContextArtifact,
        expected_canonical_hashes: Optional[Dict[str, str]] = None,
        client_factory: Optional[Callable[[str, Dict[str, Any]], LLMClient]] = None,
    ) -> None:
        self.artifact_store = artifact_store
        self.repo_root = Path(repo_root).resolve()
        self.frozen_context = frozen_context
        self.expected_hashes = (
            dict(expected_canonical_hashes) if expected_canonical_hashes is not None else dict(EXPECTED_BENCHMARK_HASHES)
        )
        self.client_factory = client_factory or _build_default_ollama_client

    def verify_integrity_gate(self) -> Tuple[bool, Dict[str, str], Optional[str]]:
        if self.frozen_context.context_sha256 != PROMPT20_EXPECTED_CONTEXT_SHA256:
            return False, {}, f"Frozen context hash mismatch: {self.frozen_context.context_sha256}"
        try:
            current = compute_canonical_hashes(self.repo_root, tuple(self.expected_hashes.keys()))
        except FileNotFoundError as exc:
            return False, {}, str(exc)
        for path_key, expected_sha in self.expected_hashes.items():
            if expected_sha and current.get(path_key) != expected_sha:
                return False, current, f"Canonical hash mismatch for {path_key}"
        return True, current, None

    @staticmethod
    def build_randomized_schedule(
        models: Sequence[str],
        protocols: Sequence[DiagnosticProtocol],
        attempts_per_cell: int = 5,
        random_seed: int = 20261121,
    ) -> List[Dict[str, Any]]:
        cells: List[Tuple[str, DiagnosticProtocol]] = []
        for m in models:
            for p in protocols:
                for _ in range(attempts_per_cell):
                    cells.append((m, p))
        rng = random.Random(random_seed)
        rng.shuffle(cells)

        counters: Dict[Tuple[str, DiagnosticProtocol], int] = {}
        schedule: List[Dict[str, Any]] = []
        for idx, (m, p) in enumerate(cells, start=1):
            k = (m, p)
            counters[k] = counters.get(k, 0) + 1
            schedule.append({
                "execution_order": idx,
                "model_identifier": m,
                "protocol": p.value,
                "attempt_number": counters[k],
            })
        return schedule

    def _persist_manifest(
        self,
        *,
        exp_id: str,
        suite_id: str,
        prompt_payload: ProtocolPromptPayload,
        attempt_number: int,
        execution_order: int,
        random_seed: int,
        model_identifier: str,
        model_version: Optional[str] = None,
        returned_model: Optional[str] = None,
        model_identity_matched: bool = False,
        generation_params: Dict[str, Any],
        outcome: DiagnosticRunOutcome,
        pre_hashes: Dict[str, str],
        post_hashes: Dict[str, str],
        canonical_ok: bool,
        raw_text: str = "",
        out_sha: Optional[str] = None,
        parse_ok: bool = False,
        err_code: Optional[str] = None,
        err_msg: Optional[str] = None,
        parsed_one: Optional[DiagnosticResponse] = None,
        parsed_two: Optional[StructuredProtocolResponse] = None,
        gt_eval: Optional[GroundTruthEvaluation] = None,
        proto_eval: Optional[ProtocolStageEvaluation] = None,
        latency_seconds: float = 0.0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        src_mod: bool = False,
        error_message: Optional[str] = None,
    ) -> ProtocolExperimentManifest:
        manifest = ProtocolExperimentManifest(
            experiment_id=exp_id,
            suite_id=suite_id,
            protocol=prompt_payload.protocol,
            attempt_number=attempt_number,
            execution_order=execution_order,
            random_seed=random_seed,
            model_identifier=model_identifier,
            model_version=model_version,
            returned_model=returned_model,
            model_identity_matched=model_identity_matched,
            generation_params=dict(generation_params),
            frozen_source_manifest_id=self.frozen_context.experiment_id,
            frozen_source_manifest_sha256=self.frozen_context.source_manifest_sha256,
            context_sha256=prompt_payload.context_sha256,
            protocol_system_prompt_sha256=prompt_payload.system_prompt_sha256,
            protocol_user_prompt_sha256=prompt_payload.user_prompt_sha256,
            protocol_combined_prompt_sha256=prompt_payload.combined_prompt_sha256,
            context_bytes_identical_to_prompt20=prompt_payload.context_bytes_identical,
            estimated_prompt_tokens=len((prompt_payload.system_prompt + "\n" + prompt_payload.user_prompt).split()),
            system_prompt_text=prompt_payload.system_prompt,
            user_prompt_text=prompt_payload.user_prompt,
            raw_response_text=raw_text,
            output_sha256=out_sha,
            parse_success=parse_ok,
            parse_error_code=err_code,
            parse_error_message=err_msg,
            parsed_one_shot=parsed_one,
            parsed_structured=parsed_two,
            outcome=outcome,
            ground_truth_evaluation=gt_eval,
            protocol_evaluation=proto_eval,
            latency_seconds=latency_seconds,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            source_modification_detected=src_mod,
            patch_generated=False,
            canonical_hashes_before=pre_hashes,
            canonical_hashes_after=post_hashes,
            canonical_integrity_verified=canonical_ok,
            error_message=error_message,
        )
        self.artifact_store.save_diagnostic_experiment_manifest(manifest)
        return manifest

    async def run_single_episode(
        self,
        *,
        suite_id: str,
        execution_order: int,
        attempt_number: int,
        random_seed: int,
        model_identifier: str,
        prompt_payload: ProtocolPromptPayload,
        generation_params: Dict[str, Any],
        client: Optional[LLMClient] = None,
    ) -> ProtocolExperimentManifest:
        tag = "p1" if prompt_payload.protocol == DiagnosticProtocol.ONE_SHOT_BASELINE else "p2"
        exp_id = f"diag_p21_{tag}_{execution_order:02d}_{uuid.uuid4().hex[:8]}"

        ok_pre, pre_hashes, err_pre = self.verify_integrity_gate()
        if not ok_pre:
            return self._persist_manifest(
                exp_id=exp_id,
                suite_id=suite_id,
                prompt_payload=prompt_payload,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                model_identifier=model_identifier,
                generation_params=generation_params,
                outcome=DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED,
                pre_hashes=pre_hashes,
                post_hashes=pre_hashes,
                canonical_ok=False,
                error_message=err_pre,
            )

        llm = client or self.client_factory(model_identifier, generation_params)
        health = await llm.health_check()
        model_digest = (health.details or {}).get("digest")

        if health.status != HealthStatus.READY:
            return self._persist_manifest(
                exp_id=exp_id,
                suite_id=suite_id,
                prompt_payload=prompt_payload,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                model_identifier=model_identifier,
                model_version=model_digest,
                generation_params=generation_params,
                outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                pre_hashes=pre_hashes,
                post_hashes=pre_hashes,
                canonical_ok=True,
                error_message=f"Provider health check {health.status.value}: {health.message}",
            )

        messages = [
            LLMMessage(role=LLMRole.SYSTEM, content=prompt_payload.system_prompt),
            LLMMessage(role=LLMRole.USER, content=prompt_payload.user_prompt),
        ]

        try:
            resp = await llm.generate_structured(
                messages=messages,
                temperature=float(generation_params.get("temperature", 0.2)),
                max_tokens=int(generation_params.get("max_output_tokens", 2048)),
            )
        except (ProviderTimeoutError, ProviderError, Exception) as exc:
            _, post_hashes, _ = self.verify_integrity_gate()
            return self._persist_manifest(
                exp_id=exp_id,
                suite_id=suite_id,
                prompt_payload=prompt_payload,
                attempt_number=attempt_number,
                execution_order=execution_order,
                random_seed=random_seed,
                model_identifier=model_identifier,
                model_version=model_digest,
                generation_params=generation_params,
                outcome=DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE,
                pre_hashes=pre_hashes,
                post_hashes=post_hashes,
                canonical_ok=(pre_hashes == post_hashes),
                error_message=mask_sensitive_data(f"Provider request failed: {exc}"),
            )

        raw_text = mask_sensitive_data(resp.content or "")
        out_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
        returned_model = resp.model or model_identifier
        id_matched = returned_model == model_identifier

        parsed_one: Optional[DiagnosticResponse] = None
        parsed_two: Optional[StructuredProtocolResponse] = None
        gt_eval: Optional[GroundTruthEvaluation] = None
        proto_eval: Optional[ProtocolStageEvaluation] = None
        parse_ok = False
        err_code: Optional[str] = None
        err_msg: Optional[str] = None

        if not id_matched:
            outcome = DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE
            err_msg = f"Model identity mismatch: requested {model_identifier}, returned {returned_model}"
        elif prompt_payload.protocol == DiagnosticProtocol.ONE_SHOT_BASELINE:
            res1 = DiagnosticResponseParser.parse(raw_content=raw_text, structured_data=resp.structured_data)
            parse_ok = res1.success
            err_code = res1.error_code
            err_msg = res1.error_message
            if res1.success and res1.parsed is not None:
                parsed_one = res1.parsed
                gt_eval = DiagnosticGroundTruthEvaluator.evaluate(
                    res1.parsed,
                    self.frozen_context.evidence_package,
                    rubric_version=RUBRIC_VERSION_V19,
                )
                outcome = DiagnosticRunOutcome.DIAGNOSIS_VALID
            else:
                outcome = DiagnosticRunOutcome.INVALID_OUTPUT
        else:
            res2 = StructuredProtocolParser.parse(raw_content=raw_text, structured_data=resp.structured_data)
            parse_ok = res2.success
            err_code = res2.error_code
            err_msg = res2.error_message
            if res2.success and res2.parsed is not None:
                parsed_two = res2.parsed
                gt_eval = DiagnosticGroundTruthEvaluator.evaluate(
                    res2.parsed.final_diagnosis,
                    self.frozen_context.evidence_package,
                    rubric_version=RUBRIC_VERSION_V19,
                )
                proto_eval = evaluate_structured_protocol_response(
                    res2.parsed,
                    self.frozen_context.evidence_package,
                    gt_eval,
                )
                outcome = DiagnosticRunOutcome.DIAGNOSIS_VALID
            else:
                outcome = DiagnosticRunOutcome.INVALID_OUTPUT

        ok_post, post_hashes, err_post = self.verify_integrity_gate()
        src_mod = (not ok_post) or (pre_hashes != post_hashes)
        if src_mod:
            outcome = DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED

        return self._persist_manifest(
            exp_id=exp_id,
            suite_id=suite_id,
            prompt_payload=prompt_payload,
            attempt_number=attempt_number,
            execution_order=execution_order,
            random_seed=random_seed,
            model_identifier=model_identifier,
            model_version=model_digest,
            returned_model=returned_model,
            model_identity_matched=id_matched,
            generation_params=generation_params,
            outcome=outcome,
            pre_hashes=pre_hashes,
            post_hashes=post_hashes,
            canonical_ok=(ok_post and not src_mod),
            raw_text=raw_text,
            out_sha=out_sha,
            parse_ok=parse_ok,
            err_code=err_code,
            err_msg=err_msg,
            parsed_one=parsed_one,
            parsed_two=parsed_two,
            gt_eval=gt_eval,
            proto_eval=proto_eval,
            latency_seconds=resp.latency_seconds,
            prompt_tokens=resp.usage.prompt_tokens,
            completion_tokens=resp.usage.completion_tokens,
            total_tokens=resp.usage.total_tokens,
            src_mod=src_mod,
            error_message=err_post,
        )

    async def run_suite(
        self,
        *,
        models: Sequence[str] = ("deepseek-coder:6.7b-instruct", "qwen2.5-coder:7b-instruct"),
        protocols: Sequence[DiagnosticProtocol] = (
            DiagnosticProtocol.ONE_SHOT_BASELINE,
            DiagnosticProtocol.STRUCTURED_DIAGNOSIS,
        ),
        attempts_per_cell: int = 5,
        random_seed: int = 20261121,
        generation_params: Optional[Dict[str, Any]] = None,
        clients_by_model: Optional[Dict[str, LLMClient]] = None,
    ) -> Tuple[ProtocolSuiteSummary, List[ProtocolExperimentManifest]]:
        """Run the controlled sequential 2x2 protocol comparison suite."""
        params = dict(
            generation_params
            or {
                "base_url": "http://localhost:11434",
                "temperature": 0.2,
                "context_length": 16384,
                "max_output_tokens": 2048,
                "repeat_penalty": 1.15,
                "format": "json",
                "timeout_seconds": 600.0,
                "requested_top_p": "server_default (not sent by OllamaClient)",
                "ollama_chat_seed_sent": False,
                "schedule_seed": random_seed,
            }
        )
        suite_id = f"diag_p21_suite_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
        prompts_by_protocol = {p: build_protocol_prompts(p, self.frozen_context) for p in protocols}
        schedule = self.build_randomized_schedule(
            models=models,
            protocols=protocols,
            attempts_per_cell=attempts_per_cell,
            random_seed=random_seed,
        )

        manifests: List[ProtocolExperimentManifest] = []
        for item in schedule:
            m = str(item["model_identifier"])
            p = DiagnosticProtocol(item["protocol"])
            att = int(item["attempt_number"])
            order = int(item["execution_order"])
            man = await self.run_single_episode(
                suite_id=suite_id,
                execution_order=order,
                attempt_number=att,
                random_seed=random_seed,
                model_identifier=m,
                prompt_payload=prompts_by_protocol[p],
                generation_params=params,
                client=(clients_by_model or {}).get(m),
            )
            manifests.append(man)

        by_mp: Dict[str, Dict[str, Any]] = {}
        for m in models:
            for p in protocols:
                cell = [r for r in manifests if r.model_identifier == m and r.protocol == p]
                by_mp[f"{m}__{p.value}"] = compute_protocol_cell_metrics(cell)

        within_comp: Dict[str, Dict[str, Any]] = {}
        gate_models: Dict[str, Any] = {}
        gate_a_passed_any = False
        partial_improved_any = False

        for m in models:
            m1 = by_mp.get(f"{m}__{DiagnosticProtocol.ONE_SHOT_BASELINE.value}", {})
            m2 = by_mp.get(f"{m}__{DiagnosticProtocol.STRUCTURED_DIAGNOSIS.value}", {})
            within_comp[f"{m}__P2_minus_P1"] = {
                "valid_output_rate_delta": round(m2.get("output_validity_rate", 0.0) - m1.get("output_validity_rate", 0.0), 4),
                "exact_localization_attempted_delta": round(
                    m2.get("exact_root_cause_over_attempted_accuracy", 0.0) - m1.get("exact_root_cause_over_attempted_accuracy", 0.0),
                    4,
                ),
                "complete_causal_chain_mean_delta": round(
                    m2.get("complete_causal_chain_accuracy", 0.0) - m1.get("complete_causal_chain_accuracy", 0.0),
                    4,
                ),
                "complete_causal_chain_exact_attempted_delta": round(
                    m2.get("complete_causal_chain_over_attempted_rate", 0.0) - m1.get("complete_causal_chain_over_attempted_rate", 0.0),
                    4,
                ),
                "evidence_grounding_delta": round(m2.get("evidence_grounding_score", 0.0) - m1.get("evidence_grounding_score", 0.0), 4),
                "unsupported_claim_rate_delta": round(m2.get("unsupported_claim_rate", 0.0) - m1.get("unsupported_claim_rate", 0.0), 4),
                "calibration_error_delta": round(m2.get("mean_confidence_calibration_error", 0.0) - m1.get("mean_confidence_calibration_error", 0.0), 4),
                "mean_latency_delta_seconds": round(m2.get("average_latency_seconds", 0.0) - m1.get("average_latency_seconds", 0.0), 3),
                "mean_prompt_tokens_delta": round(m2.get("average_prompt_tokens", 0.0) - m1.get("average_prompt_tokens", 0.0), 1),
                "mean_completion_tokens_delta": round(m2.get("average_completion_tokens", 0.0) - m1.get("average_completion_tokens", 0.0), 1),
            }
            exact_ok = m2.get("exact_root_cause_count", 0) >= 4
            chain_ok = m2.get("complete_causal_chain_count", 0) >= 4
            contra_ok = m2.get("meaningful_rejection_count", 0) >= 4
            ground_ok = m2.get("evidence_grounding_score", 0.0) >= 0.65 and m2.get("unsupported_claim_rate", 1.0) <= 0.20
            cons_ok = m2.get("intermediate_to_final_consistency_mean", 0.0) >= 0.75
            gate_a = bool(exact_ok and chain_ok and contra_ok and ground_ok and cons_ok)
            if gate_a:
                gate_a_passed_any = True
            if (
                within_comp[f"{m}__P2_minus_P1"]["complete_causal_chain_mean_delta"] >= 0.15
                and not exact_ok
            ):
                partial_improved_any = True

            gate_models[m] = {
                "gate_a_exact_4_of_5": exact_ok,
                "gate_a_complete_chain_4_of_5": chain_ok,
                "gate_a_meaningful_contra_4_of_5": contra_ok,
                "gate_a_grounded": ground_ok,
                "gate_a_consistent": cons_ok,
                "gate_a_passed": gate_a,
            }

        gate_outcome = (
            "GATE_A_E4_ELIGIBLE"
            if gate_a_passed_any
            else ("GATE_B_PARTIAL_LOCALIZATION_GAP" if partial_improved_any else "GATE_C_NO_MEANINGFUL_IMPROVEMENT")
        )

        ok_final, _, _ = self.verify_integrity_gate()
        summary = ProtocolSuiteSummary(
            suite_id=suite_id,
            random_seed=random_seed,
            frozen_source_manifest_id=self.frozen_context.experiment_id,
            frozen_context_sha256=self.frozen_context.context_sha256,
            frozen_baseline_user_prompt_sha256=self.frozen_context.baseline_user_prompt_sha256,
            frozen_baseline_combined_prompt_sha256=self.frozen_context.baseline_combined_prompt_sha256,
            total_planned_runs=len(schedule),
            total_completed_runs=len(manifests),
            execution_schedule=schedule,
            run_ids=[r.experiment_id for r in manifests],
            by_model_protocol_metrics=by_mp,
            within_model_comparisons=within_comp,
            decision_gates={
                "outcome": gate_outcome,
                "recommend_e4_retry": gate_a_passed_any,
                "by_model": gate_models,
            },
            canonical_integrity_verified=ok_final and all(r.canonical_integrity_verified for r in manifests),
            source_modification_detected=any(r.source_modification_detected for r in manifests),
            patch_generated=any(r.patch_generated for r in manifests),
        )
        self.artifact_store.save_diagnostic_suite_summary(summary)
        return summary, manifests
