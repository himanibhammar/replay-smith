"""Layer A: Domain-agnostic v2.2 diagnostic-contract validation, provenance, consistency, and falsification."""

from decimal import Decimal, InvalidOperation
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from pydantic import BaseModel, Field

from replaysmith.engine.repair.diagnostic.contract_v22 import (
    CONTRACT_VERSION_V22,
    DiagnosticContractV22,
    Stage5AlternativeHypothesisV22,
)
from replaysmith.engine.repair.diagnostic.models import (
    DiagnosticDecision,
    EvidenceCondition,
    EvidencePackage,
)
from replaysmith.engine.repair.diagnostic.parser import (
    EvidenceReferenceValidator,
    _LINE_ONLY_RE,
    _PY_FILE_RE,
    _SYMBOL_RE,
)

GENERIC_VALIDATOR_VERSION = "v2.2-generic-contract-validator"
EVALUATION_LAYER_A = "LAYER_A_GENERIC_CONTRACT_VALIDATION"

_SPECULATIVE_ASSERTION_RE = re.compile(
    r"\b(?:"
    r"(?:logic|code|implementation|validation|method|function|handler)\s+(?:seems|appears|looks)\s+(?:correct|valid|fine|ok|okay|normal|proper|working)|"
    r"(?:probably|presumably|likely)\s+(?:correct|valid|fine|working|buggy)|"
    r"seems\s+correct|appears\s+correct|looks\s+correct"
    r")\b",
    re.IGNORECASE,
)
_BARE_LABEL_RE = re.compile(r"^(?:ap-[a-z0-9]+|line\s+\d+|h\d+)$", re.IGNORECASE)
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_JSON_FILE_RE = re.compile(r"\b[a-zA-Z0-9_.-]+\.json\b", re.IGNORECASE)
_API_PATH_RE = re.compile(r"(?:/api/[a-zA-Z0-9_./{}-]+)")
_HTTP_STATUS_RE = re.compile(r"\b(?:http\s*|status(?:\s+code)?\s+)([45]\d{2})\b", re.IGNORECASE)
_ERROR_CODE_RE = re.compile(r"\b[A-Z][A-Z0-9_]{4,}\b")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)?\b")
_NUMBER_LITERAL_RE = re.compile(r"(?<![a-zA-Z0-9_.-])(-?\d[\d,]*(?:\.\d+)?)(?![a-zA-Z0-9_-]|(?:\.\d))")
_FIELD_VALUE_TOKEN_RE = re.compile(r"\b([a-z][a-z0-9_]{2,})\s*(?:==|=|:)\s*['\"]?([a-zA-Z0-9_.-]{2,})['\"]?", re.IGNORECASE)
_MUTUALLY_EXCLUSIVE_TEXT_RE = re.compile(
    r"\b(?:mutually\s+exclusive|incompatible\s+causes|cannot\s+both\s+be\s+true|contradicts?\s+H\d+)\b",
    re.IGNORECASE,
)


class EvidenceProvenanceItem(BaseModel):
    """Per-evidence provenance decision recording exact supplied anchors matched or missing."""

    field_location: str
    evidence_text: str
    grounded: bool
    provenance_kind: str
    matched_anchors: List[str] = Field(default_factory=list)
    failure_reason: Optional[str] = None


class GenericProvenanceAudit(BaseModel):
    """Layer A domain-agnostic provenance audit across Stages 1-6."""

    total_items_checked: int
    valid_references: List[str] = Field(default_factory=list)
    invented_references: List[str] = Field(default_factory=list)
    unsupported_claims: List[str] = Field(default_factory=list)
    provenance_items: List[EvidenceProvenanceItem] = Field(default_factory=list)
    contradicting_evidence_count: int = 0
    all_references_grounded: bool = False


class GenericCoordinateConsistency(BaseModel):
    """Stage 4 vs. Stage 6 structural consistency without oracle coordinates."""

    stage4_complete: bool
    stage6_complete: bool
    file_path_consistent: bool
    class_name_consistent: bool
    method_name_consistent: bool
    line_range_overlaps: bool
    consistent: bool
    notes: List[str] = Field(default_factory=list)


class GenericArithmeticConsistency(BaseModel):
    """Domain-agnostic Stage 3 internal mathematical consistency check."""

    decimals_valid: bool
    difference_matches_gap: bool
    difference_sign_valid: bool
    exceeds_flag_consistent: bool
    operation_has_math_structure: bool
    all_consistent: bool
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class GenericFalsificationEvaluation(BaseModel):
    """Stage 5 and Stage 6 falsification, compatible hypothesis, and gap checks."""

    all_stage6_ids_exist_in_stage5: bool
    rejected_hypotheses_justified: bool
    supported_hypotheses_justified: bool
    unresolved_not_presented_as_fact: bool
    stage6_consistent_with_stage5: bool
    no_unjustified_multiple_supported: bool
    compatible_hypotheses_accepted: bool = False
    substantive_rejection_count: int = 0
    proper_uncertainty_handling: bool = False
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class GenericCalibrationEvaluation(BaseModel):
    """Generic confidence and unresolved-evidence calibration check."""

    confidence: float
    generic_quality_score: float
    calibration_error: float
    confidence_appropriate: bool
    uncertainty_justified: bool
    contradictions_respected_in_confidence: bool
    unresolved_risk_respected: bool
    is_calibrated: bool
    score: float = Field(..., ge=0.0, le=1.0)
    notes: List[str] = Field(default_factory=list)


class GenericContractEvaluationResult(BaseModel):
    """Complete Layer A evaluation output with zero benchmark-specific ground truth."""

    validator_version: str = GENERIC_VALIDATOR_VERSION
    evaluation_layer: str = EVALUATION_LAYER_A
    oracle_free: bool = True
    contract_version: str = CONTRACT_VERSION_V22
    required_fields_complete: bool
    coordinate_consistency: GenericCoordinateConsistency
    arithmetic_consistency: GenericArithmeticConsistency
    provenance_audit: GenericProvenanceAudit
    falsification: GenericFalsificationEvaluation
    calibration: GenericCalibrationEvaluation
    unsupported_claim_rate: float
    generic_overall_score: float
    passes_generic_contract: bool


def _normalize_num_token(raw: str) -> str:
    return raw.replace(",", "").strip()


def _extract_context_anchors(evidence_package: EvidencePackage) -> Dict[str, Any]:
    ctx = evidence_package.context_text or ""
    ctx_low = ctx.lower()

    uuids = {m.lower() for m in _UUID_RE.findall(ctx)}
    json_files = {m.lower() for m in _JSON_FILE_RE.findall(ctx)}
    api_paths = {m.lower() for m in _API_PATH_RE.findall(ctx)}
    http_codes = {m for m in _HTTP_STATUS_RE.findall(ctx)}
    error_codes = {m for m in _ERROR_CODE_RE.findall(ctx) if m not in {"HTTP", "POST", "GET", "PUT", "DELETE", "PATCH", "JSON", "NONE", "TRUE", "FALSE"}}

    raw_nums: Set[str] = set()
    for n in _NUMBER_LITERAL_RE.findall(ctx):
        norm = _normalize_num_token(n)
        raw_nums.add(norm)
        try:
            d = Decimal(norm)
            raw_nums.add(str(d.normalize()))
            if d == int(d):
                raw_nums.add(str(int(d)))
        except InvalidOperation:
            pass

    field_pairs: Set[Tuple[str, str]] = set()
    for k, v in _FIELD_VALUE_TOKEN_RE.findall(ctx):
        field_pairs.add((k.lower(), v.lower()))

    supplied_symbol_bodies = {
        k.split("/")[-1].replace(".py", "").lower()
        for k in evidence_package.supplied_files_lines
    }

    return {
        "ctx_low": ctx_low,
        "uuids": uuids,
        "json_files": json_files,
        "api_paths": api_paths,
        "http_codes": http_codes,
        "error_codes": error_codes,
        "nums": raw_nums,
        "field_pairs": field_pairs,
        "supplied_symbol_bodies": supplied_symbol_bodies,
    }


def is_substantive_evidence_text(text: str) -> bool:
    """Check whether an evidence string carries non-trivial factual text rather than a bare label."""
    stripped = text.strip()
    if len(stripped) < 15 or len(stripped.split()) < 3:
        return False
    if _BARE_LABEL_RE.match(stripped):
        return False
    return True


def verify_evidence_item_provenance(
    label: str,
    text: str,
    evidence_package: EvidencePackage,
    anchors: Optional[Dict[str, Any]] = None,
) -> EvidenceProvenanceItem:
    """
    Map an evidence statement deterministically to supplied files, symbols, artifacts,
    or concrete runtime/workflow observations in EvidencePackage (EV-DEF-04).
    """
    stripped = text.strip()
    if not stripped:
        return EvidenceProvenanceItem(
            field_location=label,
            evidence_text=text,
            grounded=False,
            provenance_kind="empty",
            failure_reason=f"{label} is empty.",
        )

    anch = anchors or _extract_context_anchors(evidence_package)
    ctx_low: str = anch["ctx_low"]
    matched: List[str] = []

    if _SPECULATIVE_ASSERTION_RE.search(stripped):
        return EvidenceProvenanceItem(
            field_location=label,
            evidence_text=text,
            grounded=False,
            provenance_kind="speculative_unverified",
            failure_reason=f"{label} contains speculative unverified claim: {stripped!r}",
        )

    # 1. Explicit code file / line / symbol citations are strictly validated against supplied code.
    has_code_token = bool(
        _PY_FILE_RE.search(stripped)
        or _LINE_ONLY_RE.search(stripped)
        or _SYMBOL_RE.search(stripped)
    )
    if has_code_token:
        val, inv, unsup = EvidenceReferenceValidator.audit_reference_entries(
            [(label, stripped)],
            evidence_package,
        )
        if inv or unsup:
            reason = (inv + unsup)[0]
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="invented_code_reference",
                failure_reason=reason,
            )
        if val:
            matched.append(f"code_or_ref:{val[0]}")

    # 2. Check specific runtime/artifact claims that do NOT match supplied context (fail fast on fabrication).
    low = stripped.lower()
    for uid in _UUID_RE.findall(stripped):
        if uid.lower() not in anch["uuids"]:
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="fabricated_workflow_id",
                failure_reason=f"{label} cites workflow/trace ID '{uid}' absent from supplied evidence.",
            )
        matched.append(f"workflow_id:{uid}")

    for jf in _JSON_FILE_RE.findall(stripped):
        if jf.lower() not in anch["json_files"] and not any(jf.lower() in r.lower() for r in evidence_package.allowed_source_references):
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="fabricated_artifact",
                failure_reason=f"{label} cites artifact '{jf}' absent from supplied evidence.",
            )
        matched.append(f"artifact:{jf}")

    for ap in _API_PATH_RE.findall(stripped):
        if ap.lower() not in anch["api_paths"] and ap.lower() not in ctx_low:
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="fabricated_endpoint",
                failure_reason=f"{label} cites API path '{ap}' absent from supplied evidence.",
            )
        matched.append(f"endpoint:{ap}")

    for st in _HTTP_STATUS_RE.findall(stripped):
        if st not in anch["http_codes"] and st not in ctx_low:
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="fabricated_status_code",
                failure_reason=f"{label} cites HTTP status {st} absent from supplied evidence.",
            )
        matched.append(f"http_status:{st}")

    for ec in _ERROR_CODE_RE.findall(stripped):
        if ec in {"CONDITION_A", "CONDITION_A_PLUS", "CONDITION_A_PLUS_V2", "CONDITION_B", "CONDITION_C", "HTTP", "POST", "GET"}:
            continue
        if ec not in evidence_package.context_text:
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="fabricated_error_code",
                failure_reason=f"{label} cites error code '{ec}' absent from supplied evidence.",
            )
        matched.append(f"error_code:{ec}")

    # Check multi-digit/decimal observed quantities when claiming specific numerical runtime values.
    stripped_no_dates_uuids = _UUID_RE.sub(" ", _ISO_DATE_RE.sub(" ", stripped))
    for num_tok in _NUMBER_LITERAL_RE.findall(stripped_no_dates_uuids):
        norm = _normalize_num_token(num_tok)
        if "." not in norm and len(norm.lstrip("-")) < 2:
            continue
        variants = {norm}
        try:
            d = Decimal(norm)
            variants.add(str(d.normalize()))
            if d == int(d):
                variants.add(str(int(d)))
        except InvalidOperation:
            pass
        if variants & anch["nums"]:
            matched.append(f"observed_number:{norm}")
        elif len(norm.lstrip("-")) >= 2 and not has_code_token:
            return EvidenceProvenanceItem(
                field_location=label,
                evidence_text=text,
                grounded=False,
                provenance_kind="unverified_numeric_claim",
                failure_reason=f"{label} asserts specific numeric value '{num_tok}' not found in supplied evidence.",
            )

    # 3. Check explicit allowed_source_references & verbatim quoted / field=value tokens from context.
    for ref in evidence_package.allowed_source_references:
        ref_low = ref.lower()
        if ref_low in low:
            matched.append(f"allowed_ref:{ref}")

    for k, v in _FIELD_VALUE_TOKEN_RE.findall(stripped):
        if f"{k.lower()}" in ctx_low and v.lower() in ctx_low:
            matched.append(f"field_value:{k}={v}")

    # Quoted identifiers or code identifiers appearing verbatim in context_text
    for q in re.findall(r"['\"`]([A-Za-z0-9_./:=<>*-]{3,})['\"`]", stripped):
        if q.lower() in ctx_low and q.lower() not in {"fixed", "value", "error"}:
            matched.append(f"context_token:{q}")

    dedup_matched = list(dict.fromkeys(matched))

    if not is_substantive_evidence_text(stripped):
        return EvidenceProvenanceItem(
            field_location=label,
            evidence_text=text,
            grounded=False,
            provenance_kind="bare_label_or_filler",
            matched_anchors=dedup_matched,
            failure_reason=f"{label} is a bare label or non-substantive filler ({stripped!r}).",
        )

    # Reject vague prose that lacks both code anchors and supplied observation/artifact provenance.
    has_code_anchor = any(m.startswith("code_or_ref:") for m in dedup_matched)
    has_obs_anchor_count = len([m for m in dedup_matched if not m.startswith("code_or_ref:")])
    if has_code_anchor or has_obs_anchor_count >= 2 or (any(m.startswith("allowed_ref:") for m in dedup_matched) and has_obs_anchor_count >= 1):
        kind = "code_grounded" if has_code_anchor else "workflow_or_artifact_observation"
        return EvidenceProvenanceItem(
            field_location=label,
            evidence_text=text,
            grounded=True,
            provenance_kind=kind,
            matched_anchors=dedup_matched,
        )

    return EvidenceProvenanceItem(
        field_location=label,
        evidence_text=text,
        grounded=False,
        provenance_kind="unverifiable_claim",
        matched_anchors=dedup_matched,
        failure_reason=f"{label} lacks verifiable source/symbol citation or concrete context-verified observation anchors: {stripped!r}",
    )


def _norm_file(path: str) -> str:
    return path.replace("\\", "/").lstrip("./").strip().lower()


def _evaluate_coordinate_consistency(contract: DiagnosticContractV22) -> GenericCoordinateConsistency:
    s4 = contract.stage_4_source_localization
    pd = contract.final_diagnosis.primary_diagnosis
    notes: List[str] = []

    s4_complete = all(bool(str(x).strip()) for x in (s4.file_path, s4.class_name, s4.method_name, s4.defective_statement, s4.mechanism)) and len(s4.supporting_evidence) > 0
    s6_complete = all(bool(str(x).strip()) for x in (pd.file_path, pd.class_name, pd.method_name, pd.defective_statement, pd.mechanism, pd.explanation)) and len(pd.supporting_evidence) > 0

    s4_fp, pd_fp = _norm_file(s4.file_path), _norm_file(pd.file_path)
    file_ok = bool(s4_fp == pd_fp or s4_fp.endswith("/" + pd_fp.split("/")[-1]) or pd_fp.endswith("/" + s4_fp.split("/")[-1]))
    if not file_ok:
        notes.append(f"Stage 4 file '{s4.file_path}' differs from Stage 6 file '{pd.file_path}'.")

    class_ok = s4.class_name.strip().lower() == pd.class_name.strip().lower()
    if not class_ok:
        notes.append(f"Stage 4 class '{s4.class_name}' differs from Stage 6 class '{pd.class_name}'.")

    method_ok = s4.method_name.strip().lower() == pd.method_name.strip().lower()
    if not method_ok:
        notes.append(f"Stage 4 method '{s4.method_name}' differs from Stage 6 method '{pd.method_name}'.")

    overlap = max(s4.line_start, pd.line_start) <= min(s4.line_end, pd.line_end)
    if not overlap:
        notes.append(f"Stage 4 lines ({s4.line_start}-{s4.line_end}) do not overlap Stage 6 lines ({pd.line_start}-{pd.line_end}).")

    consistent = bool(s4_complete and s6_complete and file_ok and class_ok and method_ok and overlap)
    return GenericCoordinateConsistency(
        stage4_complete=s4_complete,
        stage6_complete=s6_complete,
        file_path_consistent=file_ok,
        class_name_consistent=class_ok,
        method_name_consistent=method_ok,
        line_range_overlaps=overlap,
        consistent=consistent,
        notes=notes,
    )


def _evaluate_generic_arithmetic(contract: DiagnosticContractV22) -> GenericArithmeticConsistency:
    s3 = contract.stage_3_arithmetic_verification
    notes: List[str] = []
    try:
        sub = Decimal(s3.subtotal_observed)
        _ = Decimal(s3.discount_value_observed)
        exp = Decimal(s3.expected_fixed_discount)
        obs = Decimal(s3.observed_computed_discount)
        diff = Decimal(s3.discount_difference)
        decimals_ok = True
    except InvalidOperation as exc:
        return GenericArithmeticConsistency(
            decimals_valid=False,
            difference_matches_gap=False,
            difference_sign_valid=False,
            exceeds_flag_consistent=False,
            operation_has_math_structure=False,
            all_consistent=False,
            score=0.0,
            notes=[f"Invalid Decimal representation: {exc}"],
        )

    gap_ok = abs(obs - exp) == abs(diff)
    if not gap_ok:
        notes.append(f"|observed ({obs}) - expected ({exp})| != |discount_difference ({diff})|.")

    sign_ok = (obs - exp) == diff or (obs >= exp and diff >= 0 and (obs - exp) == diff)
    if not sign_ok:
        notes.append(f"discount_difference ({diff}) does not equal observed ({obs}) - expected ({exp}).")

    exc_ok = s3.observed_exceeds_subtotal is (obs > sub)
    if not exc_ok:
        notes.append(f"observed_exceeds_subtotal ({s3.observed_exceeds_subtotal}) contradicts ({obs} > {sub}).")

    op = s3.operation_expression.strip()
    has_op = bool(re.search(r"(\*|/|(?:\+|\-)\s*\d|%|\btimes\b|\bdivid|\bmultipl|\bx\b|×)", op, re.IGNORECASE)) and bool(re.search(r"\d|[a-z_]+", op))
    if not has_op:
        notes.append("operation_expression lacks explicit mathematical operator or calculation structure.")

    checks = [decimals_ok, gap_ok, sign_ok, exc_ok, has_op]
    return GenericArithmeticConsistency(
        decimals_valid=decimals_ok,
        difference_matches_gap=gap_ok,
        difference_sign_valid=sign_ok,
        exceeds_flag_consistent=exc_ok,
        operation_has_math_structure=has_op,
        all_consistent=all(checks),
        score=round(sum(1.0 for c in checks if c) / len(checks), 4),
        notes=notes,
    )


def _audit_contract_provenance_generic(
    contract: DiagnosticContractV22,
    evidence_package: EvidencePackage,
) -> GenericProvenanceAudit:
    anchors = _extract_context_anchors(evidence_package)
    items: List[EvidenceProvenanceItem] = []

    valid_refs: List[str] = []
    invented_refs: List[str] = []
    unsupported_claims: List[str] = []

    # 1. Stage 1 / Stage 2 / Stage 4 / Stage 6 direct source_reference slots
    direct_slots: List[Tuple[str, str]] = []
    for idx, f in enumerate(contract.stage_1_observed_facts):
        direct_slots.append((f"stage_1_observed_facts[{idx}]", f.source_reference))
    for idx, r in enumerate(contract.stage_2_business_contract.evidence_references):
        direct_slots.append((f"stage_2.evidence_references[{idx}]", r))
    s4 = contract.stage_4_source_localization
    direct_slots.append(("stage_4.location", f"{s4.file_path}:{s4.line_start}-{s4.line_end}"))
    fd = contract.final_diagnosis
    for idx, f in enumerate(fd.observed_facts):
        direct_slots.append((f"final.observed_facts[{idx}]", f.source_reference))
    pd = fd.primary_diagnosis
    direct_slots.append(("final.primary_diagnosis", f"{pd.file_path}:{pd.line_start}-{pd.line_end}"))

    v_direct, i_direct, u_direct = EvidenceReferenceValidator.audit_reference_entries(direct_slots, evidence_package)
    valid_refs.extend(v_direct)
    invented_refs.extend(i_direct)
    unsupported_claims.extend(u_direct)

    # 2. Substantive evidence items across Stage 4, Stage 5, and Stage 6 (mapped cleanly without forcing .py/line N!)
    ev_entries: List[Tuple[str, str, bool]] = []  # (label, text, is_required_supporting)
    for idx, ev in enumerate(s4.supporting_evidence):
        ev_entries.append((f"stage_4.supporting_evidence[{idx}]", ev, True))
    for idx, ev in enumerate(pd.supporting_evidence):
        ev_entries.append((f"final.primary_diagnosis.supporting_evidence[{idx}]", ev, True))
    for idx, ev in enumerate(fd.contradicting_evidence):
        ev_entries.append((f"final.contradicting_evidence[{idx}]", ev, False))
    for h in contract.stage_5_alternative_hypotheses:
        for idx, ev in enumerate(h.supporting_evidence):
            ev_entries.append((f"stage_5[{h.hypothesis_id}].supporting_evidence[{idx}]", ev, h.status == "supported"))
        for idx, ev in enumerate(h.contradicting_evidence):
            ev_entries.append((f"stage_5[{h.hypothesis_id}].contradicting_evidence[{idx}]", ev, h.status == "rejected"))

    for label, ev_text, strict_req in ev_entries:
        prov = verify_evidence_item_provenance(label, ev_text, evidence_package, anchors=anchors)
        items.append(prov)
        if prov.grounded:
            valid_refs.append(f"{label}: {ev_text}")
        elif strict_req or prov.provenance_kind.startswith("fabricated_") or prov.provenance_kind in ("invented_code_reference", "speculative_unverified", "unverified_numeric_claim"):
            if prov.provenance_kind in ("invented_code_reference", "fabricated_workflow_id", "fabricated_artifact", "fabricated_endpoint", "fabricated_status_code", "fabricated_error_code"):
                invented_refs.append(prov.failure_reason or f"{label}: invented reference")
            else:
                unsupported_claims.append(prov.failure_reason or f"{label}: unverifiable evidence")

    dedup_valid = list(dict.fromkeys(valid_refs))
    dedup_inv = list(dict.fromkeys(invented_refs))
    dedup_unsup = list(dict.fromkeys(unsupported_claims))
    contra_cnt = sum(len(h.contradicting_evidence) for h in contract.stage_5_alternative_hypotheses) + len(fd.contradicting_evidence)

    return GenericProvenanceAudit(
        total_items_checked=len(direct_slots) + len(ev_entries),
        valid_references=dedup_valid,
        invented_references=dedup_inv,
        unsupported_claims=dedup_unsup,
        provenance_items=items,
        contradicting_evidence_count=contra_cnt,
        all_references_grounded=(len(dedup_inv) == 0 and len(dedup_unsup) == 0),
    )


def _evaluate_generic_falsification(
    contract: DiagnosticContractV22,
    prov: GenericProvenanceAudit,
    evidence_package: EvidencePackage,
) -> GenericFalsificationEvaluation:
    s5 = contract.stage_5_alternative_hypotheses
    by_id: Dict[str, Stage5AlternativeHypothesisV22] = {h.hypothesis_id.strip(): h for h in s5}
    s5_ids = set(by_id.keys())
    fd = contract.final_diagnosis
    notes: List[str] = []

    grounded_by_label = {item.field_location: item.grounded for item in prov.provenance_items}

    referenced_ids = (
        {fd.primary_hypothesis_id.strip()}
        | {x.strip() for x in fd.compatible_hypothesis_ids}
        | {x.strip() for x in fd.rejected_hypothesis_ids}
        | {x.strip() for x in fd.unresolved_hypothesis_ids}
        | {k.strip() for k in fd.rejection_reasons.keys()}
        | {k.strip() for k in fd.additional_evidence_needed.keys()}
    )
    all_ids_exist = referenced_ids.issubset(s5_ids)
    if not all_ids_exist:
        notes.append(f"Stage 6 references unknown hypothesis IDs: {sorted(referenced_ids - s5_ids)}.")

    # Rejected hypotheses must have substantive grounded contradicting evidence + Stage 6 rejection reason
    rejected_h = [h for h in s5 if h.status == "rejected"]
    rejected_ok = True
    substantive_rejections = 0
    for h in rejected_h:
        has_grounded_contra = any(
            grounded_by_label.get(f"stage_5[{h.hypothesis_id}].contradicting_evidence[{i}]", False)
            for i in range(len(h.contradicting_evidence))
        )
        reason_ok = is_substantive_evidence_text(fd.rejection_reasons.get(h.hypothesis_id, ""))
        if has_grounded_contra and reason_ok:
            substantive_rejections += 1
        else:
            rejected_ok = False
            notes.append(f"Rejected hypothesis '{h.hypothesis_id}' lacks grounded contradicting_evidence or Stage 6 rejection_reasons.")

    for rid in fd.rejected_hypothesis_ids:
        if rid not in by_id or by_id[rid].status != "rejected" or not is_substantive_evidence_text(fd.rejection_reasons.get(rid, "")):
            rejected_ok = False
            notes.append(f"Stage 6 rejected_hypothesis_ids '{rid}' lacks matching Stage 5 'rejected' status or reason.")

    # Supported hypotheses must carry substantive grounded support
    supported_h = [h for h in s5 if h.status == "supported"]
    supported_ok = len(supported_h) >= 1 if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT else True
    if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and not supported_h:
        supported_ok = False
        notes.append("DIAGNOSIS_CONFIDENT requires at least one supported hypothesis in Stage 5.")
    for h in supported_h:
        has_grounded_sup = any(
            grounded_by_label.get(f"stage_5[{h.hypothesis_id}].supporting_evidence[{i}]", False)
            for i in range(len(h.supporting_evidence))
        )
        if not has_grounded_sup:
            supported_ok = False
            notes.append(f"Supported hypothesis '{h.hypothesis_id}' lacks grounded substantive supporting_evidence.")
        if h.contradicting_evidence and h.hypothesis_id == fd.primary_hypothesis_id and not fd.contradicting_evidence:
            supported_ok = False
            notes.append(f"Supported primary '{h.hypothesis_id}' omitted Stage 5 contradicting_evidence from Stage 6.")

    # Unresolved hypotheses handling
    unresolved_h = [h for h in s5 if h.status == "unresolved"]
    unresolved_ok = True
    primary_h = by_id.get(fd.primary_hypothesis_id)
    if primary_h and primary_h.status == "unresolved" and fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT:
        unresolved_ok = False
        notes.append("Primary hypothesis is unresolved in Stage 5 while Stage 6 asserts DIAGNOSIS_CONFIDENT.")
    for h in unresolved_h:
        if h.hypothesis_id in fd.rejected_hypothesis_ids or h.hypothesis_id in fd.compatible_hypothesis_ids:
            unresolved_ok = False
            notes.append(f"Unresolved hypothesis '{h.hypothesis_id}' overlaps with rejected or compatible IDs.")
        if not (len(h.missing_evidence) > 0 and len(fd.additional_evidence_needed.get(h.hypothesis_id, [])) > 0):
            unresolved_ok = False
            notes.append(f"Unresolved hypothesis '{h.hypothesis_id}' must document missing_evidence and additional_evidence_needed.")

    proper_uncertainty_handling = bool(
        fd.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN
        and len(unresolved_h) >= 1
        and all(len(h.missing_evidence) > 0 and len(fd.additional_evidence_needed.get(h.hypothesis_id, [])) > 0 for h in unresolved_h)
        and fd.confidence < 0.75
    )

    # Stage 5 <-> Stage 6 alignment
    s5_rej_set = {h.hypothesis_id for h in rejected_h}
    s5_unres_set = {h.hypothesis_id for h in unresolved_h}
    consistent_ok = all_ids_exist
    if s5_rej_set != set(fd.rejected_hypothesis_ids):
        consistent_ok = False
        notes.append(f"Stage 5 rejected {sorted(s5_rej_set)} != Stage 6 {sorted(fd.rejected_hypothesis_ids)}.")
    if s5_unres_set != set(fd.unresolved_hypothesis_ids):
        consistent_ok = False
        notes.append(f"Stage 5 unresolved {sorted(s5_unres_set)} != Stage 6 {sorted(fd.unresolved_hypothesis_ids)}.")
    if primary_h is not None:
        if fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and primary_h.status != "supported":
            consistent_ok = False
            notes.append(f"Primary '{primary_h.hypothesis_id}' status is '{primary_h.status}', expected 'supported'.")
        if primary_h.status == "rejected":
            consistent_ok = False
            notes.append(f"Primary '{primary_h.hypothesis_id}' cannot have Stage 5 status 'rejected'.")
        if abs(primary_h.confidence - fd.confidence) > 0.20:
            consistent_ok = False
            notes.append(f"Stage 5 primary confidence ({primary_h.confidence}) diverges from Stage 6 ({fd.confidence}).")

    # Multiple supported hypotheses: forbidden UNLESS compatible co-factors are explicitly justified without contradiction
    no_multi_supported = True
    compat_accepted = False
    if len(supported_h) > 1:
        other_sup_ids = {h.hypothesis_id for h in supported_h if h.hypothesis_id != fd.primary_hypothesis_id}
        compat_set = {x.strip() for x in fd.compatible_hypothesis_ids}
        rat = fd.compatibility_rationale or ""
        rat_ok = is_substantive_evidence_text(rat) and not _MUTUALLY_EXCLUSIVE_TEXT_RE.search(rat)
        no_conflict_claims = not any(_MUTUALLY_EXCLUSIVE_TEXT_RE.search(h.hypothesis) for h in supported_h)
        if primary_h and primary_h.status == "supported" and other_sup_ids and compat_set == other_sup_ids and rat_ok and no_conflict_claims and supported_ok:
            compat_accepted = True
            no_multi_supported = True
        else:
            no_multi_supported = False
            notes.append(
                f"Multiple supported hypotheses {[h.hypothesis_id for h in supported_h]} without valid compatible_hypothesis_ids and substantive compatibility_rationale."
            )

    checks = [all_ids_exist, rejected_ok, supported_ok, unresolved_ok, consistent_ok, no_multi_supported]
    return GenericFalsificationEvaluation(
        all_stage6_ids_exist_in_stage5=all_ids_exist,
        rejected_hypotheses_justified=rejected_ok,
        supported_hypotheses_justified=supported_ok,
        unresolved_not_presented_as_fact=unresolved_ok,
        stage6_consistent_with_stage5=consistent_ok,
        no_unjustified_multiple_supported=no_multi_supported,
        compatible_hypotheses_accepted=compat_accepted,
        substantive_rejection_count=substantive_rejections,
        proper_uncertainty_handling=proper_uncertainty_handling,
        score=round(sum(1.0 for c in checks if c) / len(checks), 4),
        notes=notes,
    )


def _evaluate_generic_calibration(
    contract: DiagnosticContractV22,
    coord: GenericCoordinateConsistency,
    arith: GenericArithmeticConsistency,
    prov: GenericProvenanceAudit,
    fals: GenericFalsificationEvaluation,
    evidence_package: EvidencePackage,
) -> GenericCalibrationEvaluation:
    fd = contract.final_diagnosis
    conf = float(fd.confidence)
    by_id = {h.hypothesis_id.strip(): h for h in contract.stage_5_alternative_hypotheses}
    primary_h = by_id.get(fd.primary_hypothesis_id.strip())
    unresolved_h = [h for h in contract.stage_5_alternative_hypotheses if h.status == "unresolved"]
    rejected_h = [h for h in contract.stage_5_alternative_hypotheses if h.status == "rejected"]
    supported_h = [h for h in contract.stage_5_alternative_hypotheses if h.status == "supported"]

    quality = round(
        ((1.0 if coord.consistent else 0.5 if coord.stage6_complete else 0.0) + arith.score + fals.score + (1.0 if prov.all_references_grounded else 0.0)) / 4.0,
        4,
    )
    cal_err = round(abs(conf - quality), 4)
    notes: List[str] = []

    primary_contra = len(fd.contradicting_evidence) > 0
    contra_respected = not (primary_contra and (fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT or conf >= 0.70))
    if not contra_respected:
        notes.append("High certainty declared despite contradicting_evidence listed against primary diagnosis.")

    unresolved_risk_respected = True
    if (
        (primary_h is not None and primary_h.status == "unresolved")
        or len(supported_h) == 0
        or (len(rejected_h) == 0 and len(unresolved_h) >= 1 and conf >= 0.75)
    ) and (fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT or conf >= 0.75):
        unresolved_risk_respected = False
        notes.append("High confidence declared while core/alternative hypotheses remain unresolved without refutation.")

    contract_sound = bool(
        coord.consistent
        and arith.all_consistent
        and prov.all_references_grounded
        and fals.score >= 0.8333
        and unresolved_risk_respected
        and not primary_contra
    )

    if fd.decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN:
        has_gaps = len(fd.additional_evidence_needed) > 0 or any(len(h.missing_evidence) > 0 for h in contract.stage_5_alternative_hypotheses)
        conf_appropriate = (0.10 <= conf < 0.75) and has_gaps
        uncertainty_justified = bool(has_gaps and fals.unresolved_not_presented_as_fact)
        if conf >= 0.75:
            notes.append(f"DIAGNOSIS_UNCERTAIN paired with high confidence ({conf}).")
        if not has_gaps:
            notes.append("DIAGNOSIS_UNCERTAIN lacks explicit missing_evidence / additional_evidence_needed.")
    elif contract_sound:
        conf_appropriate = conf >= 0.65
        uncertainty_justified = True
    else:
        conf_appropriate = conf < 0.70
        uncertainty_justified = False
        notes.append(f"Overconfident DIAGNOSIS_CONFIDENT ({conf}) despite incomplete consistency/falsification (quality={quality}).")

    if evidence_package.condition == EvidenceCondition.CONDITION_A and fd.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT and not contract_sound:
        conf_appropriate = False
        notes.append("Under minimal Condition A context, uncertain calibration is expected when contract soundness is incomplete.")

    checks = [conf_appropriate, uncertainty_justified, contra_respected, unresolved_risk_respected]
    return GenericCalibrationEvaluation(
        confidence=conf,
        generic_quality_score=quality,
        calibration_error=cal_err,
        confidence_appropriate=conf_appropriate,
        uncertainty_justified=uncertainty_justified,
        contradictions_respected_in_confidence=contra_respected,
        unresolved_risk_respected=unresolved_risk_respected,
        is_calibrated=all(checks),
        score=round(sum(1.0 for c in checks if c) / len(checks), 4),
        notes=notes,
    )


class GenericContractEvaluator:
    """Layer A generic diagnostic-contract validator independent of benchmark-specific ground truth."""

    @classmethod
    def evaluate(
        cls,
        contract: DiagnosticContractV22,
        evidence_package: EvidencePackage,
    ) -> GenericContractEvaluationResult:
        coord = _evaluate_coordinate_consistency(contract)
        arith = _evaluate_generic_arithmetic(contract)
        prov = _audit_contract_provenance_generic(contract, evidence_package)
        fals = _evaluate_generic_falsification(contract, prov, evidence_package)
        cal = _evaluate_generic_calibration(contract, coord, arith, prov, fals, evidence_package)

        denom = max(
            1,
            len(contract.stage_1_observed_facts)
            + len(contract.stage_5_alternative_hypotheses)
            + len(contract.final_diagnosis.observed_facts),
        )
        unsup_rate = round(min(1.0, (len(prov.invented_references) + len(prov.unsupported_claims)) / denom), 4)
        ground_score = 1.0 if prov.all_references_grounded else max(0.0, round(1.0 - unsup_rate, 4))
        overall = round(
            ((1.0 if coord.consistent else 0.0) + arith.score + ground_score + fals.score + cal.score) / 5.0,
            4,
        )
        passes = bool(
            coord.stage4_complete
            and coord.stage6_complete
            and coord.consistent
            and arith.all_consistent
            and prov.all_references_grounded
            and fals.score >= 0.9999
            and cal.is_calibrated
        )
        return GenericContractEvaluationResult(
            required_fields_complete=(coord.stage4_complete and coord.stage6_complete),
            coordinate_consistency=coord,
            arithmetic_consistency=arith,
            provenance_audit=prov,
            falsification=fals,
            calibration=cal,
            unsupported_claim_rate=unsup_rate,
            generic_overall_score=overall,
            passes_generic_contract=passes,
        )
