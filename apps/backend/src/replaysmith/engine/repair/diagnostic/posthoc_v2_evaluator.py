"""Read-only post-hoc re-evaluation of historical Prompt 21 & Prompt 22 manifests under diagnostic-evaluator-v2."""

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from pydantic import BaseModel, Field

from replaysmith.engine.repair.diagnostic.evaluator_v2 import (
    EVALUATOR_VERSION_V2,
    _FORMULA_CONTRADICTION_RE,
    _substantive_evidence_item,
    evaluate_semantic_causal_texts,
)
from replaysmith.engine.repair.diagnostic.frozen_context import (
    FrozenHistoricalContextArtifact,
    load_frozen_prompt20_context,
)
from replaysmith.engine.repair.diagnostic.models import DiagnosticDecision, EvidencePackage


class PostHocRunEvaluation(BaseModel):
    """Side-by-side historical vs. v2 post-hoc scores and explicit 4-category attribution."""

    experiment_id: str
    suite_id: str
    model_identifier: str
    protocol: str
    outcome: str
    parse_error_code: Optional[str] = None
    missing_v22_fields: List[str] = Field(default_factory=list)
    original_scores: Dict[str, Any] = Field(default_factory=dict)
    posthoc_v2_scores: Dict[str, Any] = Field(default_factory=dict)
    model_output_failures: List[str] = Field(default_factory=list)
    schema_failures: List[str] = Field(default_factory=list)
    evaluator_failures: List[str] = Field(default_factory=list)
    genuine_reasoning_failures: List[str] = Field(default_factory=list)


class PostHocCohortComparisonReport(BaseModel):
    """Complete read-only post-hoc re-evaluation report comparing Prompt 21 and Prompt 22 cohorts."""

    report_version: str = "posthoc-v2-p21-p22"
    evaluator_version: str = EVALUATOR_VERSION_V2
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    source_suites: List[str] = Field(default_factory=list)
    total_runs_audited: int = 0
    per_cohort_summary: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    per_run_evaluations: List[PostHocRunEvaluation] = Field(default_factory=list)


def _mean_opt(values: Sequence[Optional[float]]) -> Optional[float]:
    clean = [v for v in values if v is not None]
    return round(sum(clean) / len(clean), 4) if clean else None


def _rate(cnt: int, denom: int) -> float:
    return round(cnt / denom, 4) if denom > 0 else 0.0


def evaluate_historical_manifest_posthoc(
    manifest_data: Dict[str, Any],
    evidence_package: EvidencePackage,
) -> PostHocRunEvaluation:
    """Re-evaluate one unmodified Prompt 21 or Prompt 22 manifest read-only under diagnostic-evaluator-v2 criteria."""
    exp_id = str(manifest_data["experiment_id"])
    suite_id = str(manifest_data["suite_id"])
    model_id = str(manifest_data["model_identifier"])
    protocol = str(manifest_data["protocol"])
    outcome = str(manifest_data["outcome"])
    err_code = manifest_data.get("parse_error_code")

    is_p2 = protocol == "PROTOCOL_2_STRUCTURED"
    missing_v22: List[str] = []
    if not is_p2:
        missing_v22.extend([
            "stage_1_observed_facts",
            "stage_2_business_contract",
            "stage_3_arithmetic_verification",
            "stage_4_source_localization",
            "stage_5_alternative_hypotheses",
        ])
    missing_v22.extend([
        "final_diagnosis.primary_diagnosis.file_path",
        "final_diagnosis.primary_diagnosis.class_name",
        "final_diagnosis.primary_diagnosis.method_name",
        "final_diagnosis.primary_diagnosis.line_start",
        "final_diagnosis.primary_diagnosis.line_end",
        "final_diagnosis.primary_diagnosis.defective_statement",
        "final_diagnosis.primary_diagnosis.supporting_evidence",
        "final_diagnosis.primary_hypothesis_id",
        "final_diagnosis.rejected_hypothesis_ids",
        "final_diagnosis.rejection_reasons",
        "final_diagnosis.unresolved_hypothesis_ids",
        "final_diagnosis.additional_evidence_needed",
    ])
    if is_p2:
        missing_v22.extend([
            "stage_4_source_localization.line_start",
            "stage_4_source_localization.line_end",
            "stage_5_alternative_hypotheses[*].missing_evidence",
            "stage_5_alternative_hypotheses[*].confidence",
        ])

    model_failures: List[str] = []
    schema_failures: List[str] = []
    eval_failures: List[str] = []
    reasoning_failures: List[str] = []

    gt = manifest_data.get("ground_truth_evaluation") or {}
    pe = manifest_data.get("protocol_evaluation") or {}

    if outcome != "DIAGNOSIS_VALID" or not gt:
        model_failures.append(f"{outcome}: {err_code or 'UNKNOWN_ERROR'}")
        return PostHocRunEvaluation(
            experiment_id=exp_id,
            suite_id=suite_id,
            model_identifier=model_id,
            protocol=protocol,
            outcome=outcome,
            parse_error_code=err_code,
            missing_v22_fields=missing_v22,
            original_scores={"valid": False, "outcome": outcome, "parse_error_code": err_code},
            posthoc_v2_scores={"valid": False, "outcome": outcome},
            model_output_failures=model_failures,
            schema_failures=schema_failures,
            evaluator_failures=eval_failures,
            genuine_reasoning_failures=reasoning_failures,
        )

    loc_sub = (gt.get("root_cause_localization") or {}).get("subchecks") or {}
    chain_sub = (gt.get("causal_chain_6step") or {}).get("subchecks") or {}
    orig_scores: Dict[str, Any] = {
        "valid": True,
        "v19_exact_localized": bool(gt.get("exact_root_cause_localized", False)),
        "v19_method_localized": bool(gt.get("method_level_localized", False)),
        "v19_correct_file": bool(loc_sub.get("correct_file", False)),
        "v19_correct_symbol": bool(loc_sub.get("correct_symbol", False)),
        "v19_correct_defective_statement": bool(loc_sub.get("correct_defective_statement", False)),
        "v19_6step_score": float(gt.get("complete_causal_chain_score", 0.0)),
        "v19_6step_complete": bool(gt.get("complete_causal_chain_correct", False)),
        "v19_step5_guard_raises_failure": bool(chain_sub.get("step_5_guard_raises_failure", False)),
        "v19_grounding_score": float((gt.get("evidence_grounding") or {}).get("score", 0.0)),
        "v19_unsup_rate": float(gt.get("unsupported_claim_rate", 0.0)),
        "v19_contradiction_meaningful": bool(gt.get("contradiction_handling_meaningful", False)),
        "v19_contradiction_score": float(gt.get("contradiction_detection_score", 0.0)),
        "v19_calibrated": bool(gt.get("is_calibrated", False)),
        "v19_cal_error": float(gt.get("confidence_calibration_error", 0.0)),
    }
    if pe:
        orig_scores["v21_stage3_arithmetic_score"] = float(pe.get("arithmetic_accuracy_score", 0.0))
        orig_scores["v21_stage4_to_6_consistency"] = float(pe.get("intermediate_to_final_consistency_score", 0.0))
        orig_scores["v21_stage5_meaningful_contra"] = bool(pe.get("stage5_meaningful_contradiction", False))
        orig_scores["v21_combined_unsup_rate"] = float(pe.get("protocol_unsupported_claim_rate", 0.0))

    # Inspect raw payload directly (NEVER backfill Stage 4 into Stage 6!)
    parsed_struct = manifest_data.get("parsed_structured") or {}
    fd = parsed_struct.get("final_diagnosis") if is_p2 else (manifest_data.get("parsed_one_shot") or {})
    assert isinstance(fd, dict)

    pd = fd.get("primary_diagnosis") or {}
    pd_loc = str(pd.get("location", ""))
    pd_mech = str(pd.get("mechanism", ""))
    pd_exp = str(pd.get("explanation", ""))
    pd_text = f"{pd_loc}\n{pd_mech}\n{pd_exp}"
    bc = fd.get("business_contract_analysis") or {}
    bc_text = f"{bc.get('expected_behavior', '')}\n{bc.get('observed_behavior', '')}\n{bc.get('violated_invariant', '')}"
    df_text = " ".join(
        f"{s.get('variable', '')} {s.get('origin', '')} {s.get('transformation', '')} {s.get('destination', '')}"
        for s in (fd.get("data_flow_analysis") or [])
    )
    facts_text = " ".join(str(f.get("fact", "")) for f in (fd.get("observed_facts") or []))
    final_all_low = f"{pd_text}\n{df_text}\n{bc_text}\n{facts_text}".lower()

    # Schema failure documentation (exact fields absent in v1.9 / v2.1 that v2.2 now requires)
    schema_failures.append("Stage 6 used free-text 'location' without dedicated class_name/method_name/line_start/line_end/defective_statement fields.")
    if not is_p2:
        schema_failures.append("One-shot v1.9 schema omitted Stage 3 arithmetic block and Stage 5 >=3-hypothesis falsification table.")
    else:
        schema_failures.append("Structured v2.1 Stage 6 lacked dedicated primary_hypothesis_id/rejection_reasons/additional_evidence_needed summary.")

    # Stage 4 vs Stage 6 raw coordinate audit (zero backfill)
    s4 = parsed_struct.get("stage_4_source_localization") or {}
    s4_has_symbol = (
        "checkoutservice" in str(s4.get("class_name", "")).lower()
        and "process_checkout" in str(s4.get("method_name", "")).lower()
    )
    final_file_ok = orig_scores["v19_correct_file"]
    final_method_ok = orig_scores["v19_correct_symbol"]
    final_stmt_ok = orig_scores["v19_correct_defective_statement"]
    final_exact_ok = bool(final_file_ok and final_method_ok and final_stmt_ok)

    if is_p2 and s4_has_symbol and not final_method_ok:
        reasoning_failures.append("Stage 4 isolated CheckoutService.process_checkout, but Stage 6 omitted process_checkout in final location/text.")
    elif not is_p2 and final_file_ok and final_stmt_ok and not final_method_ok:
        schema_failures.append("Free-text Stage 6 'location' invited path:line notation without explicit method slot.")

    if not final_file_ok:
        reasoning_failures.append(f"Final diagnosis mislocalized target file ('{pd_loc}').")
    if not final_stmt_ok and final_file_ok:
        reasoning_failures.append(f"Final diagnosis failed to isolate line 134 percentage formula ('{pd_loc}').")

    # Arithmetic audit (Stage 3 if P2; plus Stage 6 formula contradiction check for both P1 and P2)
    formula_contradicted = bool(_FORMULA_CONTRADICTION_RE.search(final_all_low) or "-1200" in final_all_low)
    arith_correct: Optional[bool] = None
    arith_notes: List[str] = []
    if is_p2:
        s3 = parsed_struct.get("stage_3_arithmetic_verification") or {}
        try:
            sub_ok = Decimal(str(s3.get("subtotal_observed", "0"))) == Decimal("1200.00")
            val_ok = Decimal(str(s3.get("discount_value_observed", "0"))) == Decimal("200.00")
            exp_ok = Decimal(str(s3.get("expected_fixed_discount", "0"))) == Decimal("200.00")
            obs_ok = Decimal(str(s3.get("observed_computed_discount", "0"))) == Decimal("2400.00")
            diff_ok = Decimal(str(s3.get("discount_difference", "0"))) == Decimal("2200.00")
            exc_ok = s3.get("observed_exceeds_subtotal") is True
            arith_correct = bool(sub_ok and val_ok and exp_ok and obs_ok and diff_ok and exc_ok and not formula_contradicted)
            if not diff_ok:
                arith_notes.append(f"Wrong discount_difference={s3.get('discount_difference')!r}")
                reasoning_failures.append(f"Stage 3 computed wrong discount_difference={s3.get('discount_difference')!r} (expected '2200.00').")
        except Exception as exc:
            arith_correct = False
            arith_notes.append(str(exc))
    if formula_contradicted:
        reasoning_failures.append("Final diagnosis proposed invalid formula (`subtotal * discount_value`) or contained `-1200` drift.")

    # Grounding check
    unsup_rate = float(pe.get("protocol_unsupported_claim_rate", gt.get("unsupported_claim_rate", 0.0))) if is_p2 else float(gt.get("unsupported_claim_rate", 0.0))
    grounding_clean = (
        len((gt.get("reference_audit") or {}).get("invented_references") or []) == 0
        and len((gt.get("reference_audit") or {}).get("unsupported_claims") or []) == 0
        and (not is_p2 or len(pe.get("protocol_invented_references") or []) == 0 and len(pe.get("protocol_unsupported_claims") or []) == 0)
    )
    if not grounding_clean:
        reasoning_failures.append("Diagnosis cited absent files/symbols (e.g., coupon_service.py) or generic ungrounded refs.")

    # Semantic causal chain re-evaluation (shared single evaluator helper with evaluator_v2.py)
    s2 = parsed_struct.get("stage_2_business_contract") or {}
    stage2_text = f"{s2.get('fixed_amount_rule', '')} {s2.get('percentage_rule', '')} {s2.get('violated_invariant', '')}" if is_p2 else ""
    s4_dist_text = str(s4.get("calculation_vs_guard_distinction", "")) if is_p2 else ""
    df_trans = " ".join(str(s.get("transformation", "")) for s in (fd.get("data_flow_analysis") or []))
    arith_ok_for_chain = (
        arith_correct if arith_correct is not None else bool(chain_sub.get("step_4_produces_2400_on_1200", False))
    ) and not formula_contradicted

    sem_eval = evaluate_semantic_causal_texts(
        pd_loc_text=pd_loc,
        pd_mech=pd_mech,
        pd_exp=pd_exp,
        df_transformations=df_trans,
        df_full=df_text,
        bc_expected=str(bc.get("expected_behavior", "")),
        bc_observed=str(bc.get("observed_behavior", "")),
        bc_invariant=str(bc.get("violated_invariant", "")),
        stage2_text=stage2_text,
        stage4_distinction=s4_dist_text,
        final_all_low=final_all_low,
        correct_defective_statement=final_stmt_ok,
        arithmetic_passed=arith_ok_for_chain,
        grounding_clean=grounding_clean,
    )
    sem_steps = {
        "business_condition_identified": sem_eval.business_condition_identified.passed,
        "defective_calculation_identified": sem_eval.defective_calculation_identified.passed,
        "numerical_reasoning_correct": sem_eval.numerical_reasoning_correct.passed,
        "guard_or_invariant_identified": sem_eval.guard_or_invariant_identified.passed,
        "invariant_violation_explained": sem_eval.invariant_violation_explained.passed,
        "violation_connected_to_observed_failure": sem_eval.violation_connected_to_observed_failure.passed,
    }
    sem_score = sem_eval.overall_score
    sem_complete = sem_eval.all_passed

    # Detect evaluator brittleness explicitly where semantic checks recover guarded/failure steps blocked ONLY by v1.9 literal substrings
    if sem_complete and (not orig_scores["v19_6step_complete"]) and (not orig_scores["v19_step5_guard_raises_failure"]):
        eval_failures.append(
            "v1.9.0 literal step_5_guard_raises_failure rejected a complete semantic causal explanation lacking exact 'discount_amount > subtotal'/'line 135' and '500'/'httpexception' tokens."
        )
    elif (sem_score > orig_scores["v19_6step_score"]) and (not orig_scores["v19_step5_guard_raises_failure"]) and sem_steps["guard_or_invariant_identified"] and sem_steps["invariant_violation_explained"] and sem_steps["violation_connected_to_observed_failure"]:
        eval_failures.append(
            "v1.9.0 literal step_5_guard_raises_failure penalized semantic guard+failure phrasing."
        )

    # Falsification & contradiction audit
    cands = fd.get("candidate_root_causes") or []
    s6_contra_nonempty = any(_substantive_evidence_item(c) for item in cands for c in (item.get("contradicting_evidence") or []))
    s5_list = parsed_struct.get("stage_5_alternative_hypotheses") or [] if is_p2 else []
    multi_supported_flag = False
    s5_contra_sound = False
    if is_p2 and s5_list:
        supported_hyps = [h for h in s5_list if h.get("status") == "supported"]
        rejected_hyps = [h for h in s5_list if h.get("status") == "rejected"]
        multi_supported_flag = len(supported_hyps) > 1
        s5_contra_sound = (
            len(supported_hyps) == 1
            and len(rejected_hyps) >= 1
            and all(any(_substantive_evidence_item(c) for c in (h.get("contradicting_evidence") or [])) for h in rejected_hyps)
        )
        if multi_supported_flag:
            reasoning_failures.append(
                f"Stage 5 marked multiple competing hypotheses concurrently supported ({[h.get('hypothesis_id') for h in supported_hyps]})."
            )
        if not any(_substantive_evidence_item(c) for h in s5_list for c in (h.get("contradicting_evidence") or [])):
            reasoning_failures.append("Stage 5 left contradicting_evidence empty or non-substantive across all hypotheses.")
    if not s6_contra_nonempty:
        reasoning_failures.append("Stage 6 final_diagnosis left contradicting_evidence empty.")

    # Calibration check under v2
    conf = float(pd.get("confidence", 0.0))
    decision = str(fd.get("decision", ""))
    falsification_sound = bool(is_p2 and s5_contra_sound and s6_contra_nonempty)
    cal_v2_ok = bool(
        (final_exact_ok and sem_complete and falsification_sound and grounding_clean and decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT.value and conf >= 0.65)
        or (decision == DiagnosticDecision.DIAGNOSIS_UNCERTAIN.value and conf < 0.70 and len(fd.get("missing_evidence") or []) > 0)
    )
    if not cal_v2_ok and decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT.value and conf >= 0.75:
        reasoning_failures.append(f"Overconfident DIAGNOSIS_CONFIDENT (conf={conf}) despite incomplete localization/falsification.")

    v2_scores = {
        "valid": True,
        "final_exact_localized": final_exact_ok,
        "final_method_identified": final_method_ok,
        "final_defective_statement": final_stmt_ok,
        "arithmetic_correct": arith_correct,
        "arithmetic_notes": arith_notes,
        "semantic_6step_score": sem_score,
        "semantic_6step_complete": sem_complete,
        "semantic_6step_subchecks": sem_steps,
        "contradiction_present_final": s6_contra_nonempty,
        "contradiction_sound_stage5": s5_contra_sound if is_p2 else None,
        "multi_supported_without_justification": multi_supported_flag if is_p2 else None,
        "falsification_sound": falsification_sound,
        "grounding_clean": grounding_clean,
        "unsupported_claim_rate": unsup_rate,
        "calibration_v2_sound": cal_v2_ok,
        "stage4_symbol_captured": s4_has_symbol if is_p2 else None,
        "stage4_to_stage6_method_consistent": (final_method_ok if s4_has_symbol else True) if is_p2 else None,
    }

    return PostHocRunEvaluation(
        experiment_id=exp_id,
        suite_id=suite_id,
        model_identifier=model_id,
        protocol=protocol,
        outcome=outcome,
        parse_error_code=err_code,
        missing_v22_fields=missing_v22,
        original_scores=orig_scores,
        posthoc_v2_scores=v2_scores,
        model_output_failures=model_failures,
        schema_failures=schema_failures,
        evaluator_failures=eval_failures,
        genuine_reasoning_failures=reasoning_failures,
    )


def run_posthoc_reevaluation(
    repo_root: Path,
    suite_paths: Sequence[Path],
    frozen_context: Optional[FrozenHistoricalContextArtifact] = None,
) -> PostHocCohortComparisonReport:
    """Audit all persisted Prompt 21 & Prompt 22 manifests read-only and summarize per cohort."""
    frozen = frozen_context or load_frozen_prompt20_context(repo_root)
    exp_dir = Path(repo_root) / "storage" / "workflows" / "repair" / "diagnostic_experiments"
    evals: List[PostHocRunEvaluation] = []
    suite_ids: List[str] = []

    for sp in suite_paths:
        suite_data = json.loads(Path(sp).read_text(encoding="utf-8"))
        suite_ids.append(str(suite_data["suite_id"]))
        for rid in suite_data["run_ids"]:
            m_data = json.loads((exp_dir / f"{rid}.json").read_text(encoding="utf-8"))
            evals.append(evaluate_historical_manifest_posthoc(m_data, frozen.evidence_package))

    by_cohort: Dict[str, List[PostHocRunEvaluation]] = {}
    for ev in evals:
        key = f"{ev.model_identifier}__{ev.protocol}"
        by_cohort.setdefault(key, []).append(ev)

    cohort_summary: Dict[str, Dict[str, Any]] = {}
    for key, runs in by_cohort.items():
        n_att = len(runs)
        valid_runs = [r for r in runs if r.outcome == "DIAGNOSIS_VALID"]
        n_val = len(valid_runs)
        is_p2 = any(r.protocol == "PROTOCOL_2_STRUCTURED" for r in runs)

        cohort_summary[key] = {
            "attempted_runs": n_att,
            "valid_runs": n_val,
            "original_exact_localization_valid": f"{sum(1 for r in valid_runs if r.original_scores.get('v19_exact_localized'))}/{n_val}",
            "posthoc_final_exact_localization_valid": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('final_exact_localized'))}/{n_val}",
            "final_method_identified_valid": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('final_method_identified'))}/{n_val}",
            "final_defective_statement_valid": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('final_defective_statement'))}/{n_val}",
            "arithmetic_correct_valid": (
                f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('arithmetic_correct') is True)}/{n_val}"
                if is_p2
                else "N/A (Stage 3 absent in P1)"
            ),
            "original_v19_6step_mean": _mean_opt([r.original_scores.get("v19_6step_score") for r in valid_runs]),
            "original_v19_6step_complete": f"{sum(1 for r in valid_runs if r.original_scores.get('v19_6step_complete'))}/{n_val}",
            "posthoc_v2_semantic_6step_mean": _mean_opt([r.posthoc_v2_scores.get("semantic_6step_score") for r in valid_runs]),
            "posthoc_v2_semantic_6step_complete": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('semantic_6step_complete'))}/{n_val}",
            "contradiction_present_final": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('contradiction_present_final'))}/{n_val}",
            "contradiction_sound_stage5": (
                f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('contradiction_sound_stage5'))}/{n_val}"
                if is_p2
                else "N/A"
            ),
            "multi_supported_errors": (
                sum(1 for r in valid_runs if r.posthoc_v2_scores.get("multi_supported_without_justification"))
                if is_p2
                else 0
            ),
            "grounding_clean_valid": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('grounding_clean'))}/{n_val}",
            "mean_unsupported_claim_rate": _mean_opt([r.posthoc_v2_scores.get("unsupported_claim_rate") for r in valid_runs]),
            "original_calibrated_runs": f"{sum(1 for r in valid_runs if r.original_scores.get('v19_calibrated'))}/{n_val}",
            "posthoc_v2_calibrated_runs": f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('calibration_v2_sound'))}/{n_val}",
            "stage4_to_stage6_method_consistent_valid": (
                f"{sum(1 for r in valid_runs if r.posthoc_v2_scores.get('stage4_to_stage6_method_consistent'))}/{n_val}"
                if is_p2
                else "N/A"
            ),
            "failure_attribution_counts": {
                "model_output_failure_runs": sum(1 for r in runs if r.model_output_failures),
                "schema_failure_runs": sum(1 for r in runs if r.schema_failures),
                "evaluator_failure_runs": sum(1 for r in runs if r.evaluator_failures),
                "genuine_reasoning_failure_runs": sum(1 for r in runs if r.genuine_reasoning_failures),
            },
        }

    return PostHocCohortComparisonReport(
        source_suites=suite_ids,
        total_runs_audited=len(evals),
        per_cohort_summary=cohort_summary,
        per_run_evaluations=evals,
    )
