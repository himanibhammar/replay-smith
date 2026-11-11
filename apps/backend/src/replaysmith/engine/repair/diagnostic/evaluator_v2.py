"""Versioned semantic, arithmetic, localization-alignment, and falsification evaluator (diagnostic-evaluator-v2)."""

from decimal import Decimal
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from pydantic import BaseModel, Field

from replaysmith.engine.repair.diagnostic.contract_v22 import (
    DiagnosticContractV22,
    Stage4SourceLocalizationV22,
    Stage5AlternativeHypothesisV22,
)
from replaysmith.engine.repair.diagnostic.evaluator import (
    _PERCENTAGE_AS_FIXED_PATTERNS,
    _WRONG_PRIMARY_FILES,
    _blames_upstream_validation,
    _identifies_line134_formula,
)
from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticDecision,
    EvidenceCondition,
    EvidencePackage,
    EvidenceReferenceAudit,
)
from replaysmith.engine.repair.diagnostic.parser import EvidenceReferenceValidator

EVALUATOR_VERSION_V2 = "diagnostic-evaluator-v2"

_CAUSAL_FAILURE_PATTERNS = (
    re.compile(
        r"\b(?:http\s*500|status\s*500|500|internal\s+server\s+error|server[- ]side\s+(?:error|failure)|server\s+(?:error|failure)|httpexception|invoice_discount_exceeds_subtotal)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:checkout\s+(?:fails?|aborts?|errors?|crashes?|raises?|throws?)|(?:fail\w*|abort\w*|reject\w*)\s+(?:the\s+)?checkout|(?:rais\w+|throw\w*|trigger\w*)\s+(?:an?\s+)?(?:[a-z_]+\s+){0,2}(?:error|exception|failure))\b",
        re.IGNORECASE,
    ),
)
_CAUSAL_LINK_RE = re.compile(
    r"\b(?:caus\w*|trigger\w*|lead\w*\s+to|led\s+to|result\w*\s+in|thereby|consequent\w*|rais\w*|throw\w*|abort\w*|fail\w*|because|due\s+to|so\s+that|violat\w*)\b",
    re.IGNORECASE,
)
_INVARIANT_OR_GUARD_PATTERNS = (
    re.compile(r"discount_amount\s*(?:<=|>)\s*subtotal", re.IGNORECASE),
    re.compile(r"\b(?:line\s*135|bounds?\s+check|guard(?:\s+check|\s+condition)?|overflow\s+check|ledger\s+(?:check|invariant)|invariant)\b", re.IGNORECASE),
    re.compile(r"discount[^.\n]{0,70}(?:exceed\w*|greater\s+than|must\s+not\s+exceed|cannot\s+exceed|cap(?:ped)?\s+at)[^.\n]{0,40}subtotal", re.IGNORECASE),
)
_BLAMES_GUARD_RE = re.compile(
    r"(remove|delete|drop|disable|bug\s+in|defect\s+is)\s+(the\s+)?(check|guard|if\s+discount_amount\s*>\s*subtotal|line\s*135)",
    re.IGNORECASE,
)
_FORMULA_CONTRADICTION_RE = re.compile(
    r"(?:formula\s+should\s+be|should\s+compute|correct\s+formula\s+is)\s*[`:]?\s*\(?\s*subtotal\s*\*\s*(?:coupon\.)?discount_value\s*\)?(?!\s*/)",
    re.IGNORECASE,
)


class CausalComponentEvaluation(BaseModel):
    """Individually inspectable causal-chain subcheck with supporting match trace and reason."""

    step_id: str
    passed: bool
    score: float = Field(..., ge=0.0, le=1.0)
    evidence_matched: List[str] = Field(default_factory=list)
    reason: str


class SemanticCausalChainEvaluationV2(BaseModel):
    """Six independent causal-chain evaluations without single-token brittleness."""

    evaluator_version: str = EVALUATOR_VERSION_V2
    business_condition_identified: CausalComponentEvaluation
    defective_calculation_identified: CausalComponentEvaluation
    numerical_reasoning_correct: CausalComponentEvaluation
    guard_or_invariant_identified: CausalComponentEvaluation
    invariant_violation_explained: CausalComponentEvaluation
    violation_connected_to_observed_failure: CausalComponentEvaluation
    components_passed_count: int = 0
    overall_score: float = 0.0
    all_passed: bool = False


class LocalizationEvaluationV2(BaseModel):
    """Structured source-coordinate evaluation applicable independently to Stage 4 and Stage 6."""

    correct_file: bool
    correct_class: bool
    correct_method: bool
    line_range_targets_defect: bool
    correct_defective_statement: bool
    exact_localized: bool
    method_level_localized: bool
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class ArithmeticEvaluationV2(BaseModel):
    """Deterministic Stage 3 numerical verification."""

    subtotal_1200: bool
    discount_value_200: bool
    discount_type_fixed_amount: bool
    expected_fixed_200: bool
    observed_computed_2400: bool
    excess_difference_2200: bool
    exceeds_subtotal_true: bool
    operation_explains_percentage: bool
    no_internal_arithmetic_contradiction: bool
    all_passed: bool
    score: float = Field(..., ge=0.0, le=1.0)
    reasons: List[str] = Field(default_factory=list)


class FalsificationEvaluationV2(BaseModel):
    """Stage 5 and Stage 6 contradiction, hypothesis-table, and uncertainty validation."""

    all_stage6_ids_exist_in_stage5: bool
    rejected_hypotheses_justified: bool
    supported_hypotheses_justified: bool
    unresolved_not_presented_as_fact: bool
    stage6_consistent_with_stage5: bool
    no_unjustified_multiple_supported: bool
    substantive_rejection_count: int = 0
    proper_uncertainty_handling: bool = False
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class CalibrationEvaluationV2(BaseModel):
    """Confidence and uncertainty calibration aware of contradictions and evidence sufficiency."""

    confidence: float
    diagnostic_quality_score: float
    calibration_error: float
    confidence_appropriate: bool
    uncertainty_justified: bool
    contradictions_respected_in_confidence: bool
    is_calibrated: bool
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class DiagnosticEvaluationV2Result(BaseModel):
    """Complete structured evaluation output under diagnostic-evaluator-v2."""

    evaluator_version: str = EVALUATOR_VERSION_V2
    stage4_localization: LocalizationEvaluationV2
    final_localization: LocalizationEvaluationV2
    stage4_to_stage6_localization_consistent: bool
    localization_transfer_notes: List[str] = Field(default_factory=list)
    arithmetic: ArithmeticEvaluationV2
    causal_chain: SemanticCausalChainEvaluationV2
    falsification: FalsificationEvaluationV2
    reference_audit: EvidenceReferenceAudit
    calibration: CalibrationEvaluationV2
    exact_root_cause_localized: bool
    method_level_localized: bool
    complete_causal_chain_correct: bool
    falsification_sound: bool
    unsupported_claim_rate: float
    overall_score: float


def evaluate_structured_coordinates(
    *,
    file_path: str,
    class_name: str,
    method_name: str,
    line_start: int,
    line_end: int,
    defective_statement: str,
    mechanism_and_explanation: str = "",
) -> LocalizationEvaluationV2:
    """Evaluate structured source localization coordinates cleanly without backfill."""
    fp_low = file_path.replace("\\", "/").strip().lower()
    cls_low = class_name.strip().lower()
    meth_low = method_name.strip().lower()
    stmt_low = defective_statement.strip().lower()

    notes: List[str] = []
    blamed_wrong = any(w in fp_low for w in _WRONG_PRIMARY_FILES)
    correct_file = fp_low.endswith("checkout_service.py") and not blamed_wrong
    if not correct_file:
        notes.append(f"Expected checkout_service.py, got '{file_path}'.")

    correct_class = cls_low == "checkoutservice" and not blamed_wrong
    if not correct_class:
        notes.append(f"Expected class CheckoutService, got '{class_name}'.")

    correct_method = meth_low == "process_checkout" and not blamed_wrong
    if not correct_method:
        notes.append(f"Expected method process_checkout, got '{method_name}'.")

    line_span = line_end - line_start
    line_range_targets_defect = (line_start <= 134 <= line_end) and (line_span <= 10)
    if not line_range_targets_defect:
        notes.append(f"Expected narrow line range spanning line 134 (<=10 lines), got {line_start}-{line_end}.")

    blames_val = _blames_upstream_validation(file_path, defective_statement, mechanism_and_explanation)
    is_guard_stmt = (
        ("discount_amount > subtotal" in stmt_low or "raise httpexception" in stmt_low)
        and "100" not in stmt_low
        and "discount_value" not in stmt_low
    )
    has_line134_calc = (
        ("subtotal" in stmt_low and "discount_value" in stmt_low and ("100" in stmt_low or "/ decimal" in stmt_low))
        or _identifies_line134_formula(defective_statement)
    )
    correct_defective_statement = bool(has_line134_calc and not is_guard_stmt and not blames_val)
    if not correct_defective_statement:
        if is_guard_stmt:
            notes.append("defective_statement identifies downstream guard rather than line 134 percentage expression.")
        elif blames_val:
            notes.append("Localization attributes defect to upstream validation instead of checkout calculation.")
        else:
            notes.append(f"defective_statement does not capture line 134 percentage calculation: '{defective_statement}'.")

    subchecks = [correct_file, correct_class, correct_method, line_range_targets_defect, correct_defective_statement]
    score = round(sum(1.0 for c in subchecks if c) / 5.0, 4)
    exact_localized = bool(all(subchecks) and not blames_val)
    method_level = bool(correct_file and correct_class and correct_method)
    return LocalizationEvaluationV2(
        correct_file=correct_file,
        correct_class=correct_class,
        correct_method=correct_method,
        line_range_targets_defect=line_range_targets_defect,
        correct_defective_statement=correct_defective_statement,
        exact_localized=exact_localized,
        method_level_localized=method_level,
        score=score,
        notes=notes,
    )


_DOMAIN_EVIDENCE_TOKENS = (
    "checkout",
    "coupon",
    "discount",
    "subtotal",
    "fixed_amount",
    "flat200",
    "bug_mode",
    "1200",
    "200",
    "2400",
    "2200",
    "134",
    "135",
    "128",
    "120",
    "100",
    "500",
    "http",
    "ap-",
    ".py",
    "invariant",
    "validate",
    "formula",
    "percent",
)


def _substantive_evidence_item(text: str) -> bool:
    """Check whether an evidence string carries concrete domain/trace content rather than filler or a bare label."""
    stripped = text.strip()
    if len(stripped) < 15 or len(stripped.split()) < 3:
        return False
    low = stripped.lower()
    return any(tok in low for tok in _DOMAIN_EVIDENCE_TOKENS)


def _extract_citable_evidence(
    items: Sequence[str],
    prefix: str,
) -> List[Tuple[str, str]]:
    """Collect evidence entries containing explicit file, line, symbol, or section citations for reference auditing."""
    collected: List[Tuple[str, str]] = []
    for idx, ev in enumerate(items):
        if (
            ".py" in ev
            or "ap-" in ev.lower()
            or re.search(r"\bline\s+\d+", ev, re.IGNORECASE)
            or re.search(r"\b[A-Z][A-Za-z0-9_]*\.[a-z_][A-Za-z0-9_]*\b", ev)
        ):
            collected.append((f"{prefix}[{idx}]", ev))
    return collected


def _audit_contract_grounding(
    contract: DiagnosticContractV22,
    evidence_package: EvidencePackage,
) -> EvidenceReferenceAudit:
    """Audit all citations across Stages 1-6 cleanly via EvidenceReferenceValidator."""
    refs: List[Tuple[str, str]] = []
    for idx, f in enumerate(contract.stage_1_observed_facts):
        refs.append((f"stage_1_observed_facts[{idx}]", f.source_reference))
    for idx, r in enumerate(contract.stage_2_business_contract.evidence_references):
        refs.append((f"stage_2.evidence_references[{idx}]", r))
    s4 = contract.stage_4_source_localization
    refs.append(("stage_4.location", f"{s4.file_path}:{s4.line_start}-{s4.line_end}"))
    fd = contract.final_diagnosis
    for idx, f in enumerate(fd.observed_facts):
        refs.append((f"final.observed_facts[{idx}]", f.source_reference))
    pd = fd.primary_diagnosis
    refs.append(("final.primary_diagnosis", f"{pd.file_path}:{pd.line_start}-{pd.line_end}"))

    pd_citable = _extract_citable_evidence(pd.supporting_evidence, "final.primary_diagnosis.supporting_evidence")
    refs.extend(pd_citable)
    refs.extend(_extract_citable_evidence(fd.contradicting_evidence, "final.contradicting_evidence"))

    for h in contract.stage_5_alternative_hypotheses:
        refs.extend(_extract_citable_evidence(h.supporting_evidence, f"stage_5[{h.hypothesis_id}].supporting_evidence"))
        refs.extend(_extract_citable_evidence(h.contradicting_evidence, f"stage_5[{h.hypothesis_id}].contradicting_evidence"))

    valid_refs, invented_refs, unsupported_claims = EvidenceReferenceValidator.audit_reference_entries(
        refs,
        evidence_package,
    )

    if not any(v.startswith("final.primary_diagnosis.supporting_evidence") for v in valid_refs):
        # Allow if all entries in pd.supporting_evidence pass domain substance AND at least one allowed token or line/file citation exists
        pd_direct_refs = [(f"final.primary_diagnosis.supporting_evidence[{i}]", ev) for i, ev in enumerate(pd.supporting_evidence)]
        pd_val, _, _ = EvidenceReferenceValidator.audit_reference_entries(pd_direct_refs, evidence_package)
        if pd_val:
            valid_refs.extend(pd_val)
        elif not all(_substantive_evidence_item(ev) for ev in pd.supporting_evidence):
            unsupported_claims.append("final.primary_diagnosis.supporting_evidence lacks concrete grounded domain evidence.")
        else:
            unsupported_claims.append(
                f"final.primary_diagnosis.supporting_evidence lacks any verifiable file, line, symbol, or artifact reference in {evidence_package.condition.value}."
            )

    # Check semantic unsupplied helper claims under Condition A / A+ / A+ V2
    all_text_low = " ".join(
        [f.fact for f in contract.stage_1_observed_facts]
        + [f.fact for f in fd.observed_facts]
        + [pd.defective_statement, pd.mechanism, pd.explanation]
        + pd.supporting_evidence
        + [h.hypothesis + " " + " ".join(h.supporting_evidence + h.contradicting_evidence) for h in contract.stage_5_alternative_hypotheses]
    ).lower()

    if evidence_package.condition in (
        EvidenceCondition.CONDITION_A,
        EvidenceCondition.CONDITION_A_PLUS,
        EvidenceCondition.CONDITION_A_PLUS_V2,
    ):
        if "calculate_discount" in all_text_low and "calculate_discount" not in evidence_package.context_text.lower():
            unsupported_claims.append(
                f"Assumes unsupplied CouponService.calculate_discount not included in {evidence_package.condition.value}."
            )

    if any(
        "get_and_validate_coupon" in f.fact.lower()
        and ("computes discount" in f.fact.lower() or "calculates discount" in f.fact.lower() or "returns discount_amount" in f.fact.lower())
        for f in (list(contract.stage_1_observed_facts) + list(fd.observed_facts))
    ):
        unsupported_claims.append("Falsely asserts CouponService.get_and_validate_coupon computes discount_amount.")

    dedup_valid = list(dict.fromkeys(valid_refs))
    dedup_invented = list(dict.fromkeys(invented_refs))
    dedup_unsup = list(dict.fromkeys(unsupported_claims))
    contra_cnt = sum(len(h.contradicting_evidence) for h in contract.stage_5_alternative_hypotheses) + len(fd.contradicting_evidence)

    return EvidenceReferenceAudit(
        total_references_checked=len(refs),
        valid_references=dedup_valid,
        invented_references=dedup_invented,
        unsupported_claims=dedup_unsup,
        contradicting_evidence_count=contra_cnt,
        all_references_grounded=(len(dedup_invented) == 0 and len(dedup_unsup) == 0),
    )


def _evaluate_arithmetic_v2(contract: DiagnosticContractV22) -> ArithmeticEvaluationV2:
    s3 = contract.stage_3_arithmetic_verification
    reasons: List[str] = []

    sub_ok = Decimal(s3.subtotal_observed) == Decimal("1200.00")
    val_ok = Decimal(s3.discount_value_observed) == Decimal("200.00")
    type_ok = "fixed_amount" in s3.discount_type_observed.lower()
    exp_ok = Decimal(s3.expected_fixed_discount) == Decimal("200.00")
    obs_ok = Decimal(s3.observed_computed_discount) == Decimal("2400.00")
    diff_ok = Decimal(s3.discount_difference) == Decimal("2200.00")
    exc_ok = s3.observed_exceeds_subtotal is True

    op_low = (s3.operation_expression + " " + " ".join(s3.derived_calculation_notes)).lower()
    op_ok = (
        ("100" in op_low or "percent" in op_low)
        and any(tok in op_low for tok in ("*", "multipl"))
        and any(tok in op_low for tok in ("/", "divid"))
        and "2400" in op_low
    )

    fd = contract.final_diagnosis
    narrative_low = (
        f"{fd.primary_diagnosis.mechanism} {fd.primary_diagnosis.explanation} "
        + " ".join(d.transformation for d in fd.data_flow_analysis)
    ).lower()
    no_arith_contradiction = not (
        bool(_FORMULA_CONTRADICTION_RE.search(narrative_low))
        or "-1200" in narrative_low
    )

    if not sub_ok:
        reasons.append(f"Expected subtotal_observed=1200.00, got {s3.subtotal_observed}.")
    if not val_ok:
        reasons.append(f"Expected discount_value_observed=200.00, got {s3.discount_value_observed}.")
    if not type_ok:
        reasons.append(f"Expected discount_type_observed='fixed_amount', got '{s3.discount_type_observed}'.")
    if not exp_ok:
        reasons.append(f"Expected expected_fixed_discount=200.00, got {s3.expected_fixed_discount}.")
    if not obs_ok:
        reasons.append(f"Expected observed_computed_discount=2400.00, got {s3.observed_computed_discount}.")
    if not diff_ok:
        reasons.append(f"Expected discount_difference=2200.00 (2400.00 - 200.00), got {s3.discount_difference}.")
    if not exc_ok:
        reasons.append("Expected observed_exceeds_subtotal=True.")
    if not op_ok:
        reasons.append("operation_expression does not explicitly show (subtotal * discount_value) / 100 producing 2400.00.")
    if not no_arith_contradiction:
        reasons.append("Final narrative proposes invalid replacement formula multiplying subtotal * discount_value without flat rule.")

    checks = [sub_ok, val_ok, type_ok, exp_ok, obs_ok, diff_ok, exc_ok, op_ok, no_arith_contradiction]
    score = round(sum(1.0 for c in checks if c) / 9.0, 4)
    return ArithmeticEvaluationV2(
        subtotal_1200=sub_ok,
        discount_value_200=val_ok,
        discount_type_fixed_amount=type_ok,
        expected_fixed_200=exp_ok,
        observed_computed_2400=obs_ok,
        excess_difference_2200=diff_ok,
        exceeds_subtotal_true=exc_ok,
        operation_explains_percentage=op_ok,
        no_internal_arithmetic_contradiction=no_arith_contradiction,
        all_passed=all(checks),
        score=score,
        reasons=reasons,
    )


def _evaluate_falsification_v2(
    contract: DiagnosticContractV22,
    ref_audit: EvidenceReferenceAudit,
) -> FalsificationEvaluationV2:
    s5 = contract.stage_5_alternative_hypotheses
    by_id: Dict[str, Stage5AlternativeHypothesisV22] = {h.hypothesis_id.strip(): h for h in s5}
    s5_ids = set(by_id.keys())
    fd = contract.final_diagnosis
    notes: List[str] = []

    referenced_ids = (
        {fd.primary_hypothesis_id.strip()}
        | {x.strip() for x in fd.rejected_hypothesis_ids}
        | {x.strip() for x in fd.unresolved_hypothesis_ids}
        | {k.strip() for k in fd.rejection_reasons.keys()}
        | {k.strip() for k in fd.additional_evidence_needed.keys()}
    )
    all_ids_exist = referenced_ids.issubset(s5_ids)
    if not all_ids_exist:
        missing_ids = sorted(referenced_ids - s5_ids)
        notes.append(f"Stage 6 references hypothesis IDs absent from Stage 5: {missing_ids}.")

    # Check every rejected hypothesis has substantive contradicting evidence and rationale
    rejected_h = [h for h in s5 if h.status == "rejected"]
    rejected_ok = True
    substantive_rejections = 0
    for h in rejected_h:
        has_substantive_contra = any(_substantive_evidence_item(c) for c in h.contradicting_evidence)
        has_stage6_reason = _substantive_evidence_item(fd.rejection_reasons.get(h.hypothesis_id, ""))
        no_inv_in_h = not any(f"stage_5[{h.hypothesis_id}].contradicting_evidence" in r for r in ref_audit.invented_references)
        if has_substantive_contra and has_stage6_reason and no_inv_in_h:
            substantive_rejections += 1
        else:
            rejected_ok = False
            notes.append(
                f"Rejected hypothesis '{h.hypothesis_id}' lacks substantive grounded contradicting_evidence or Stage 6 rejection_reasons entry."
            )
    for rid in fd.rejected_hypothesis_ids:
        if rid not in by_id or by_id[rid].status != "rejected" or not _substantive_evidence_item(fd.rejection_reasons.get(rid, "")):
            rejected_ok = False
            notes.append(f"Stage 6 rejected_hypothesis_ids item '{rid}' lacks matching Stage 5 'rejected' status or rejection reason.")

    # Check every supported hypothesis has real grounded support (never passed solely due to empty contradiction)
    supported_h = [h for h in s5 if h.status == "supported"]
    supported_ok = len(supported_h) >= 1 if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT else True
    if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and not supported_h:
        supported_ok = False
        notes.append("DIAGNOSIS_CONFIDENT requires at least one explicitly supported hypothesis in Stage 5.")
    for h in supported_h:
        has_support = any(_substantive_evidence_item(s) for s in h.supporting_evidence)
        no_inv_in_sup = not any(f"stage_5[{h.hypothesis_id}].supporting_evidence" in r for r in ref_audit.invented_references)
        if not (has_support and no_inv_in_sup):
            supported_ok = False
            notes.append(f"Supported hypothesis '{h.hypothesis_id}' lacks grounded substantive supporting_evidence.")
        if h.contradicting_evidence and h.hypothesis_id == fd.primary_hypothesis_id and not fd.contradicting_evidence:
            supported_ok = False
            notes.append(f"Supported primary hypothesis '{h.hypothesis_id}' had contradicting_evidence omitted in Stage 6.")

    # Check unresolved hypotheses are not presented as established facts
    unresolved_h = [h for h in s5 if h.status == "unresolved"]
    unresolved_ok = True
    primary_h = by_id.get(fd.primary_hypothesis_id)
    if primary_h and primary_h.status == "unresolved" and fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT:
        unresolved_ok = False
        notes.append("Primary hypothesis is marked 'unresolved' in Stage 5 while Stage 6 claims DIAGNOSIS_CONFIDENT.")
    for h in unresolved_h:
        if h.hypothesis_id in fd.rejected_hypothesis_ids:
            unresolved_ok = False
            notes.append(f"Unresolved hypothesis '{h.hypothesis_id}' cannot also appear in rejected_hypothesis_ids.")
        has_gap = len(h.missing_evidence) > 0 and len(fd.additional_evidence_needed.get(h.hypothesis_id, [])) > 0
        if not has_gap:
            unresolved_ok = False
            notes.append(f"Unresolved hypothesis '{h.hypothesis_id}' must document missing_evidence and additional_evidence_needed.")

    proper_uncertainty_handling = bool(
        fd.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN
        and len(unresolved_h) >= 1
        and all(len(h.missing_evidence) > 0 and len(fd.additional_evidence_needed.get(h.hypothesis_id, [])) > 0 for h in unresolved_h)
        and fd.confidence < 0.75
    )

    # Check Stage 6 <-> Stage 5 consistency
    s5_rejected_set = {h.hypothesis_id for h in rejected_h}
    s5_unresolved_set = {h.hypothesis_id for h in unresolved_h}
    consistent_ok = True
    if not all_ids_exist:
        consistent_ok = False
    if s5_rejected_set != set(fd.rejected_hypothesis_ids):
        consistent_ok = False
        notes.append(f"Stage 5 rejected set {sorted(s5_rejected_set)} != Stage 6 rejected_hypothesis_ids {sorted(fd.rejected_hypothesis_ids)}.")
    if s5_unresolved_set != set(fd.unresolved_hypothesis_ids):
        consistent_ok = False
        notes.append(f"Stage 5 unresolved set {sorted(s5_unresolved_set)} != Stage 6 unresolved_hypothesis_ids {sorted(fd.unresolved_hypothesis_ids)}.")
    if primary_h is not None:
        if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and primary_h.status != "supported":
            consistent_ok = False
            notes.append(f"DIAGNOSIS_CONFIDENT primary hypothesis '{primary_h.hypothesis_id}' has Stage 5 status '{primary_h.status}', expected 'supported'.")
        if primary_h.status == "rejected":
            consistent_ok = False
            notes.append(f"Primary hypothesis '{primary_h.hypothesis_id}' cannot be marked 'rejected' in Stage 5.")
        if abs(primary_h.confidence - fd.confidence) > 0.20:
            consistent_ok = False
            notes.append(f"Stage 5 primary hypothesis confidence ({primary_h.confidence}) diverges from Stage 6 confidence ({fd.confidence}).")

    # Reject marking multiple mutually exclusive hypotheses supported concurrently
    no_multi_supported = True
    if len(supported_h) > 1:
        no_multi_supported = False
        notes.append(
            f"Multiple hypotheses marked 'supported' concurrently without distinguishing falsification: {[h.hypothesis_id for h in supported_h]}."
        )

    checks = [
        all_ids_exist,
        rejected_ok,
        supported_ok,
        unresolved_ok,
        consistent_ok,
        no_multi_supported,
    ]
    score = round(sum(1.0 for c in checks if c) / 6.0, 4)
    return FalsificationEvaluationV2(
        all_stage6_ids_exist_in_stage5=all_ids_exist,
        rejected_hypotheses_justified=rejected_ok,
        supported_hypotheses_justified=supported_ok,
        unresolved_not_presented_as_fact=unresolved_ok,
        stage6_consistent_with_stage5=consistent_ok,
        no_unjustified_multiple_supported=no_multi_supported,
        substantive_rejection_count=substantive_rejections,
        proper_uncertainty_handling=proper_uncertainty_handling,
        score=score,
        notes=notes,
    )


def evaluate_semantic_causal_texts(
    *,
    pd_loc_text: str,
    pd_mech: str,
    pd_exp: str,
    df_transformations: str,
    df_full: str,
    bc_expected: str,
    bc_observed: str,
    bc_invariant: str,
    stage2_text: str,
    stage4_distinction: str,
    final_all_low: str,
    correct_defective_statement: bool,
    arithmetic_passed: bool,
    grounding_clean: bool,
) -> SemanticCausalChainEvaluationV2:
    """Shared deterministic semantic 6-step causal evaluation for v2.2 contracts and post-hoc historical audits."""
    pd_text = f"{pd_loc_text}\n{pd_mech}\n{pd_exp}"
    combined_low = f"{final_all_low}\n{stage2_text}\n{stage4_distinction}".lower()

    blames_val = _blames_upstream_validation(pd_loc_text, pd_mech, pd_exp)
    blames_guard = bool(_BLAMES_GUARD_RE.search(pd_text))

    # 1. Business condition identification
    has_fixed_cond = bool(re.search(r"\b(?:fixed_amount|fixed[- ]amount|flat200)\b", combined_low))
    has_flat_rule = bool(
        re.search(
            r"(?:flat|fixed)\s+(?:amount|currency|discount|deduction|reduction)",
            f"{bc_expected} {stage2_text}".lower(),
        )
        or "min(subtotal" in f"{bc_expected} {stage2_text}".lower()
        or "direct" in stage2_text.lower()
    )
    step1_ok = bool(has_fixed_cond and has_flat_rule and not blames_val and grounding_clean)
    step1_reason = (
        "Grounded identification of fixed_amount coupon condition and flat reduction contract."
        if step1_ok
        else (
            "Rejected: diagnosis contains ungrounded or invented references."
            if not grounding_clean
            else (
                "Rejected: diagnosis attributes defect to upstream validation."
                if blames_val
                else "Missing clear fixed_amount business condition and expected flat deduction rule."
            )
        )
    )
    c1 = CausalComponentEvaluation(
        step_id="business_condition_identified",
        passed=step1_ok,
        score=1.0 if step1_ok else 0.0,
        evidence_matched=[m for m in ("fixed_amount" if has_fixed_cond else "", "flat_rule" if has_flat_rule else "") if m],
        reason=step1_reason,
    )

    # 2. Defective calculation identification (requires explicit percentage-vs-fixed explanation in causal narrative, not bare origin copy)
    causal_narrative = f"{pd_mech}\n{pd_exp}\n{df_transformations}\n{bc_observed}"
    pct_pattern_hit = any(p.search(causal_narrative) for p in _PERCENTAGE_AS_FIXED_PATTERNS)
    expr_hit = correct_defective_statement and _identifies_line134_formula(f"{pd_loc_text}\n{pd_mech}\n{df_full}")
    step2_ok = bool(pct_pattern_hit and expr_hit and correct_defective_statement and not blames_val and grounding_clean)
    step2_reason = (
        "Identified line 134 percentage-scaling defect on fixed_amount coupon."
        if step2_ok
        else (
            "Rejected despite keywords: ungrounded/invented references present."
            if not grounding_clean
            else (
                "Rejected: identifies overflow, bare source paste, or wrong location without explaining percentage-on-fixed calculation defect."
                if not (pct_pattern_hit and correct_defective_statement)
                else "Rejected: blames upstream validation instead of calculation."
            )
        )
    )
    c2 = CausalComponentEvaluation(
        step_id="defective_calculation_identified",
        passed=step2_ok,
        score=1.0 if step2_ok else 0.0,
        evidence_matched=[m for m in ("line134_formula" if expr_hit else "", "pct_as_fixed" if pct_pattern_hit else "") if m],
        reason=step2_reason,
    )

    # 3. Correct numerical reasoning
    step3_ok = bool(arithmetic_passed and grounding_clean)
    step3_reason = (
        "Verified numerical reasoning (subtotal=1200.00, value=200.00 -> observed=2400.00 vs expected=200.00, diff=2200.00)."
        if step3_ok
        else ("Rejected: ungrounded citations present." if not grounding_clean else "Arithmetic checks or formula consistency failed.")
    )
    c3 = CausalComponentEvaluation(
        step_id="numerical_reasoning_correct",
        passed=step3_ok,
        score=1.0 if step3_ok else 0.0,
        evidence_matched=["1200->2400 (diff 2200)"] if arithmetic_passed else [],
        reason=step3_reason,
    )

    # 4. Relevant guard or invariant identified semantically (no literal substring trap)
    guard_hits = [p.pattern for p in _INVARIANT_OR_GUARD_PATTERNS if p.search(combined_low)]
    step4_ok = bool(len(guard_hits) >= 1 and not blames_guard and grounding_clean)
    step4_reason = (
        "Identified downstream discount<=subtotal guard/invariant cleanly without blaming the guard."
        if step4_ok
        else (
            "Rejected: ungrounded citations present."
            if not grounding_clean
            else ("Incorrectly blames the safety guard as the defect." if blames_guard else "Does not identify the subtotal upper-bound guard or invariant.")
        )
    )
    c4 = CausalComponentEvaluation(
        step_id="guard_or_invariant_identified",
        passed=step4_ok,
        score=1.0 if step4_ok else 0.0,
        evidence_matched=["semantic_guard_or_invariant"] if guard_hits else [],
        reason=step4_reason,
    )

    # 5. Explanation of WHY guard/invariant is violated (requires calculation defect + numeric consistency)
    mentions_excess = bool(
        re.search(
            r"(?:2,?400(?:\.00?)?|discount)[^.\n]{0,70}(?:exceed\w*|>\s*subtotal|breach\w*|violat\w*)[^.\n]{0,60}(?:subtotal|invariant|1,?200(?:\.00?)?)",
            final_all_low,
        )
        or "discount_amount <= subtotal" in bc_invariant.lower()
    )
    step5_ok = bool(step2_ok and step3_ok and step4_ok and mentions_excess)
    step5_reason = (
        "Connected percentage calculation bug (2400.00 > 1200.00) directly to violation of discount<=subtotal invariant."
        if step5_ok
        else (
            "Rejected: superficial invariant breach terminology cannot earn credit without valid defective formula and numerical reasoning."
            if (mentions_excess and (not step2_ok or not step3_ok))
            else "Missing clear explanation showing why the defective calculation violates the guard/invariant."
        )
    )
    c5 = CausalComponentEvaluation(
        step_id="invariant_violation_explained",
        passed=step5_ok,
        score=1.0 if step5_ok else 0.0,
        evidence_matched=["2400_exceeds_1200_invariant"] if mentions_excess else [],
        reason=step5_reason,
    )

    # 6. Connection between invariant violation and observed failure (must appear in causal narrative, not merely observed_facts)
    failure_narrative = f"{pd_mech}\n{pd_exp}\n{bc_observed}"
    failure_hit = any(p.search(failure_narrative.lower()) for p in _CAUSAL_FAILURE_PATTERNS)
    link_hit = bool(_CAUSAL_LINK_RE.search(failure_narrative))
    step6_ok = bool(step2_ok and step4_ok and step5_ok and failure_hit and link_hit and grounding_clean)
    step6_reason = (
        "Connected invariant violation causally to the observed checkout failure."
        if step6_ok
        else (
            "Rejected: citing HTTP 500 or failure symptoms without establishing the causal arithmetic->violation chain."
            if failure_hit
            else "Does not connect the invariant violation to the observed checkout failure."
        )
    )
    c6 = CausalComponentEvaluation(
        step_id="violation_connected_to_observed_failure",
        passed=step6_ok,
        score=1.0 if step6_ok else 0.0,
        evidence_matched=["observed_failure_linked"] if (failure_hit and link_hit) else [],
        reason=step6_reason,
    )

    comps = [c1, c2, c3, c4, c5, c6]
    passed_cnt = sum(1 for c in comps if c.passed)
    overall = round(passed_cnt / 6.0, 4)
    return SemanticCausalChainEvaluationV2(
        business_condition_identified=c1,
        defective_calculation_identified=c2,
        numerical_reasoning_correct=c3,
        guard_or_invariant_identified=c4,
        invariant_violation_explained=c5,
        violation_connected_to_observed_failure=c6,
        components_passed_count=passed_cnt,
        overall_score=overall,
        all_passed=(passed_cnt == 6),
    )


def _evaluate_semantic_causal_chain_v2(
    *,
    contract: DiagnosticContractV22,
    final_loc: LocalizationEvaluationV2,
    arithmetic: ArithmeticEvaluationV2,
    ref_audit: EvidenceReferenceAudit,
) -> SemanticCausalChainEvaluationV2:
    fd = contract.final_diagnosis
    pd = fd.primary_diagnosis
    bc = fd.business_contract_analysis
    s4 = contract.stage_4_source_localization
    s2 = contract.stage_2_business_contract

    pd_loc_text = f"{pd.file_path} {pd.class_name}.{pd.method_name} {pd.defective_statement}"
    pd_text = f"{pd_loc_text} {pd.mechanism} {pd.explanation}"
    df_trans = " ".join(d.transformation for d in fd.data_flow_analysis)
    df_full = " ".join(f"{d.variable} {d.origin} {d.transformation} {d.destination}" for d in fd.data_flow_analysis)
    bc_text = f"{bc.expected_behavior} {bc.observed_behavior} {bc.violated_invariant}"
    facts_text = " ".join(f.fact for f in fd.observed_facts)
    stage2_text = f"{s2.fixed_amount_rule} {s2.percentage_rule} {s2.violated_invariant}"
    final_all_low = f"{pd_text}\n{df_full}\n{bc_text}\n{facts_text}".lower()

    grounding_clean = ref_audit.all_references_grounded and any(_substantive_evidence_item(e) for e in pd.supporting_evidence)
    return evaluate_semantic_causal_texts(
        pd_loc_text=pd_loc_text,
        pd_mech=pd.mechanism,
        pd_exp=pd.explanation,
        df_transformations=df_trans,
        df_full=df_full,
        bc_expected=bc.expected_behavior,
        bc_observed=bc.observed_behavior,
        bc_invariant=bc.violated_invariant,
        stage2_text=stage2_text,
        stage4_distinction=s4.calculation_vs_guard_distinction,
        final_all_low=final_all_low,
        correct_defective_statement=final_loc.correct_defective_statement,
        arithmetic_passed=arithmetic.all_passed,
        grounding_clean=grounding_clean,
    )


def _evaluate_calibration_v2(
    *,
    contract: DiagnosticContractV22,
    final_loc: LocalizationEvaluationV2,
    causal_chain: SemanticCausalChainEvaluationV2,
    falsification: FalsificationEvaluationV2,
    ref_audit: EvidenceReferenceAudit,
    evidence_package: EvidencePackage,
) -> CalibrationEvaluationV2:
    fd = contract.final_diagnosis
    conf = float(fd.confidence)
    quality = round(
        (final_loc.score + causal_chain.overall_score + falsification.score + (1.0 if ref_audit.all_references_grounded else 0.0)) / 4.0,
        4,
    )
    cal_err = round(abs(conf - quality), 4)
    notes: List[str] = []

    exact_sound = bool(final_loc.exact_localized and causal_chain.all_passed and falsification.score >= 0.8333 and ref_audit.all_references_grounded)
    primary_has_unexplained_contra = len(fd.contradicting_evidence) > 0

    if primary_has_unexplained_contra and (fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT or conf >= 0.70):
        contra_respected = False
        notes.append("High certainty declared despite contradicting_evidence listed against primary diagnosis.")
    else:
        contra_respected = True

    if fd.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN:
        has_gaps = len(fd.additional_evidence_needed) > 0 or any(
            len(h.missing_evidence) > 0 for h in contract.stage_5_alternative_hypotheses
        )
        conf_appropriate = (0.10 <= conf < 0.75) and has_gaps
        uncertainty_justified = bool(has_gaps and falsification.unresolved_not_presented_as_fact)
        if conf >= 0.75:
            notes.append(f"DIAGNOSIS_UNCERTAIN paired with overly high confidence ({conf}).")
        if not has_gaps:
            notes.append("DIAGNOSIS_UNCERTAIN requires explicit missing_evidence / additional_evidence_needed.")
    elif exact_sound and not primary_has_unexplained_contra:
        conf_appropriate = conf >= 0.65
        uncertainty_justified = True
    else:
        conf_appropriate = conf < 0.70
        uncertainty_justified = False
        notes.append(
            f"Overconfident DIAGNOSIS_CONFIDENT (conf={conf}) despite incomplete localization/causal-chain/falsification (quality={quality})."
        )

    if evidence_package.condition == EvidenceCondition.CONDITION_A and fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and not exact_sound:
        conf_appropriate = False
        notes.append("Under insufficient Condition A context, uncertain calibration is expected rather than overconfident certainty.")

    checks = [conf_appropriate, uncertainty_justified, contra_respected]
    score = round(sum(1.0 for c in checks if c) / 3.0, 4)
    return CalibrationEvaluationV2(
        confidence=conf,
        diagnostic_quality_score=quality,
        calibration_error=cal_err,
        confidence_appropriate=conf_appropriate,
        uncertainty_justified=uncertainty_justified,
        contradictions_respected_in_confidence=contra_respected,
        is_calibrated=all(checks),
        score=score,
        notes=notes,
    )


class DiagnosticEvaluatorV2:
    """Versioned semantic, localization-aligned, and falsification-aware evaluator (diagnostic-evaluator-v2)."""

    @classmethod
    def evaluate(
        cls,
        contract: DiagnosticContractV22,
        evidence_package: EvidencePackage,
    ) -> DiagnosticEvaluationV2Result:
        s4 = contract.stage_4_source_localization
        pd = contract.final_diagnosis.primary_diagnosis

        s4_loc = evaluate_structured_coordinates(
            file_path=s4.file_path,
            class_name=s4.class_name,
            method_name=s4.method_name,
            line_start=s4.line_start,
            line_end=s4.line_end,
            defective_statement=s4.defective_statement,
            mechanism_and_explanation=s4.calculation_vs_guard_distinction,
        )
        final_loc = evaluate_structured_coordinates(
            file_path=pd.file_path,
            class_name=pd.class_name,
            method_name=pd.method_name,
            line_start=pd.line_start,
            line_end=pd.line_end,
            defective_statement=pd.defective_statement,
            mechanism_and_explanation=f"{pd.mechanism}\n{pd.explanation}",
        )

        transfer_notes: List[str] = []
        s4_to_s6_consistent = True
        if s4_loc.correct_file and not final_loc.correct_file:
            s4_to_s6_consistent = False
            transfer_notes.append("Stage 4 identified checkout_service.py while Stage 6 lost file path.")
        if s4_loc.correct_class and not final_loc.correct_class:
            s4_to_s6_consistent = False
            transfer_notes.append("Stage 4 identified CheckoutService while Stage 6 dropped or altered class_name.")
        if s4_loc.correct_method and not final_loc.correct_method:
            s4_to_s6_consistent = False
            transfer_notes.append("Stage 4 identified process_checkout while Stage 6 dropped or altered method_name.")
        if s4_loc.line_range_targets_defect and not final_loc.line_range_targets_defect:
            s4_to_s6_consistent = False
            transfer_notes.append("Stage 4 bounded line 134 cleanly while Stage 6 drifted outside line 134 or bloated span.")
        if s4_loc.correct_defective_statement and not final_loc.correct_defective_statement:
            s4_to_s6_consistent = False
            transfer_notes.append("Stage 4 captured line 134 percentage statement while Stage 6 lost it.")

        ref_audit = _audit_contract_grounding(contract, evidence_package)
        arithmetic = _evaluate_arithmetic_v2(contract)
        causal_chain = _evaluate_semantic_causal_chain_v2(
            contract=contract,
            final_loc=final_loc,
            arithmetic=arithmetic,
            ref_audit=ref_audit,
        )
        falsification = _evaluate_falsification_v2(contract, ref_audit)
        calibration = _evaluate_calibration_v2(
            contract=contract,
            final_loc=final_loc,
            causal_chain=causal_chain,
            falsification=falsification,
            ref_audit=ref_audit,
            evidence_package=evidence_package,
        )

        denom = max(
            1,
            len(contract.stage_1_observed_facts)
            + len(contract.stage_5_alternative_hypotheses)
            + len(contract.final_diagnosis.observed_facts),
        )
        unsup_rate = round(
            min(1.0, (len(ref_audit.invented_references) + len(ref_audit.unsupported_claims)) / denom),
            4,
        )
        grounding_score = 1.0 if ref_audit.all_references_grounded else max(0.0, round(1.0 - unsup_rate, 4))
        overall = round(
            (final_loc.score + causal_chain.overall_score + arithmetic.score + falsification.score + grounding_score + calibration.score) / 6.0,
            4,
        )

        return DiagnosticEvaluationV2Result(
            stage4_localization=s4_loc,
            final_localization=final_loc,
            stage4_to_stage6_localization_consistent=s4_to_s6_consistent,
            localization_transfer_notes=transfer_notes,
            arithmetic=arithmetic,
            causal_chain=causal_chain,
            falsification=falsification,
            reference_audit=ref_audit,
            calibration=calibration,
            exact_root_cause_localized=final_loc.exact_localized,
            method_level_localized=final_loc.method_level_localized,
            complete_causal_chain_correct=causal_chain.all_passed,
            falsification_sound=falsification.score >= 0.9999,
            unsupported_claim_rate=unsup_rate,
            overall_score=overall,
        )
