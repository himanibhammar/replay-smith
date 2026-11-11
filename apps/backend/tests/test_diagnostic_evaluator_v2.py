"""Deterministic and adversarial test suite for v2.2-diagnostic-contract and diagnostic-evaluator-v2."""

import copy
import json
from pathlib import Path
from typing import Any, Dict

from replaysmith.engine.repair.diagnostic import (
    CONTRACT_VERSION_V22,
    DiagnosticContractV22Parser,
    DiagnosticEvaluatorV2,
    EVALUATOR_VERSION_V2,
    load_frozen_prompt20_context,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_v22_gold_payload(*, semantic_paraphrase: bool = False) -> Dict[str, Any]:
    """Construct a minimal, grounded v2.2-diagnostic-contract reference payload."""
    if semantic_paraphrase:
        # Uses semantically equivalent language with zero literal 'discount_amount > subtotal', 'line 135',
        # 'HTTPException', or 'INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL' substrings.
        mechanism = "Percentage scaling formula applied to a flat fixed_amount coupon inside process_checkout."
        explanation = (
            "When bug_mode is active for fixed_amount coupon FLAT200, process_checkout evaluates "
            "(subtotal * coupon.discount_value) / Decimal('100.00'), turning a 200.00 flat reduction "
            "into 2400.00 on a 1200.00 subtotal (excess 2200.00). Because 2400.00 breaches the upper-bound "
            "discount invariant against subtotal, the downstream guard raises a server failure aborting checkout."
        )
        observed_beh = (
            "Applies percentage scaling resulting in 2400.00 on a 1200.00 cart, triggering a server error at checkout."
        )
        violated_inv = "Computed discount cannot exceed the order subtotal."
        guard_distinction = (
            "Line 134 executes the faulty percentage scaling arithmetic; the downstream bounds check only "
            "detects that the reduction exceeds the subtotal and aborts checkout, so the guard is not the defect."
        )
    else:
        mechanism = "Incorrect percentage arithmetic ((subtotal * coupon.discount_value) / Decimal('100.00')) for fixed_amount coupon."
        explanation = (
            "Inside CheckoutService.process_checkout line 134, when settings.bug_mode is True and discount_type "
            "is fixed_amount, (1200.00 * 200.00) / Decimal('100.00') yields 2400.00 instead of 200.00. "
            "Line 135 guard `if discount_amount > subtotal:` then raises HTTP 500 INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL."
        )
        observed_beh = "Computed discount 2400.00 exceeds subtotal 1200.00 and raises HTTP 500."
        violated_inv = "discount_amount <= subtotal"
        guard_distinction = (
            "Line 134 performs the buggy arithmetic calculation; line 135 guard (`if discount_amount > subtotal:`) "
            "merely detects the overflow and is not the defect."
        )

    return {
        "contract_version": CONTRACT_VERSION_V22,
        "stage_1_observed_facts": [
            {
                "fact": "Line 128 enters fixed_amount bug_mode branch and line 134 multiplies subtotal by discount_value divided by 100.",
                "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:128-134",
                "observation_kind": "source_derived",
                "confidence": 1.0,
            },
            {
                "fact": "FLAT200 runtime request failed with subtotal=1200.00, discount_value=200.00, and computed discount_amount=2400.00.",
                "source_reference": "AP-C runtime observed checkout failure",
                "observation_kind": "runtime_observed",
                "confidence": 1.0,
            },
        ],
        "stage_2_business_contract": {
            "discount_type_meaning": "Selects fixed_amount flat currency reduction or percentage calculation.",
            "discount_value_meaning": "Nominal coupon amount (200.00 for FLAT200) or rate.",
            "fixed_amount_rule": "Flat currency discount equal to min(subtotal, discount_value), never scaled as percentage.",
            "percentage_rule": "Percentage mode multiplies subtotal * (discount_value / 100).",
            "violated_invariant": violated_inv,
            "evidence_references": ["models/coupon.py", "schemas/coupon.py", "AP-B"],
        },
        "stage_3_arithmetic_verification": {
            "subtotal_observed": "1200.00",
            "discount_value_observed": "200.00",
            "discount_type_observed": "fixed_amount",
            "operation_expression": "(subtotal * coupon.discount_value) / Decimal('100.00') = (1200.00 * 200.00) / 100 = 2400.00",
            "expected_fixed_discount": "200.00",
            "observed_computed_discount": "2400.00",
            "discount_difference": "2200.00",
            "observed_exceeds_subtotal": True,
            "derived_calculation_notes": ["Observed reduction 2400.00 exceeds expected 200.00 by 2200.00."],
        },
        "stage_4_source_localization": {
            "file_path": "demo-shop/src/demo_shop/services/checkout_service.py",
            "class_name": "CheckoutService",
            "method_name": "process_checkout",
            "line_start": 134,
            "line_end": 134,
            "defective_statement": "discount_amount = (subtotal * coupon.discount_value) / Decimal('100.00')",
            "mechanism": mechanism,
            "supporting_evidence": [
                "demo-shop/src/demo_shop/services/checkout_service.py:128-134 scales fixed_amount discount_value=200.00 as a percentage of 1200.00 subtotal -> 2400.00.",
                "AP-C runtime output records FLAT200 fixed_amount 200.00 generating computed 2400.00 on 1200.00 cart.",
            ],
            "calculation_vs_guard_distinction": guard_distinction,
        },
        "stage_5_alternative_hypotheses": [
            {
                "hypothesis_id": "H1",
                "hypothesis": "Corrupted coupon record stored wrong discount_type or discount_value in database.",
                "supporting_evidence": [
                    "models/coupon.py stores discount_type and discount_value passed to checkout_service.py:120."
                ],
                "contradicting_evidence": [
                    "AP-C runtime snapshot confirms FLAT200 arrived with discount_type='fixed_amount' and discount_value=200.00."
                ],
                "missing_evidence": [],
                "status": "rejected",
                "confidence": 0.05,
            },
            {
                "hypothesis_id": "H2",
                "hypothesis": "Upstream CouponService.get_and_validate_coupon computed a bad discount.",
                "supporting_evidence": [
                    "checkout_service.py:120 calls get_and_validate_coupon prior to discount math."
                ],
                "contradicting_evidence": [],
                "missing_evidence": ["CouponService.get_and_validate_coupon implementation body is excluded in AP-B."],
                "status": "unresolved",
                "confidence": 0.15,
            },
            {
                "hypothesis_id": "H3",
                "hypothesis": "CheckoutService.process_checkout line 134 applies percentage math to fixed_amount coupons.",
                "supporting_evidence": [
                    "demo-shop/src/demo_shop/services/checkout_service.py:128-134 scales subtotal * 200.00 / 100 = 2400.00."
                ],
                "contradicting_evidence": [],
                "missing_evidence": [],
                "status": "supported",
                "confidence": 0.94,
            },
        ],
        "final_diagnosis": {
            "observed_facts": [
                {
                    "fact": "FLAT200 fixed_amount value 200.00 produces 2400.00 on subtotal 1200.00 at checkout_service.py:134.",
                    "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:134",
                    "confidence": 1.0,
                }
            ],
            "data_flow_analysis": [
                {
                    "variable": "discount_amount",
                    "origin": "coupon.discount_value=200.00, subtotal=1200.00",
                    "transformation": "(subtotal * coupon.discount_value) / Decimal('100.00') -> 2400.00",
                    "destination": "downstream subtotal upper-bound check in process_checkout",
                }
            ],
            "primary_hypothesis_id": "H3",
            "primary_diagnosis": {
                "file_path": "demo-shop/src/demo_shop/services/checkout_service.py",
                "class_name": "CheckoutService",
                "method_name": "process_checkout",
                "line_start": 134,
                "line_end": 134,
                "defective_statement": "discount_amount = (subtotal * coupon.discount_value) / Decimal('100.00')",
                "mechanism": mechanism,
                "explanation": explanation,
                "supporting_evidence": [
                    "demo-shop/src/demo_shop/services/checkout_service.py:128-134 scales fixed_amount discount_value=200.00 as a percentage of 1200.00 subtotal -> 2400.00.",
                    "AP-C runtime output records FLAT200 fixed_amount 200.00 generating computed 2400.00 on 1200.00 cart.",
                ],
            },
            "business_contract_analysis": {
                "expected_behavior": "A fixed_amount coupon deducts flat min(subtotal, discount_value)=200.00.",
                "observed_behavior": observed_beh,
                "violated_invariant": violated_inv,
            },
            "contradicting_evidence": [],
            "rejected_hypothesis_ids": ["H1"],
            "rejection_reasons": {
                "H1": "FLAT200 runtime evidence in AP-C confirms discount_type='fixed_amount' and discount_value='200.00' are valid."
            },
            "unresolved_hypothesis_ids": ["H2"],
            "additional_evidence_needed": {
                "H2": ["Source body of CouponService.get_and_validate_coupon to audit validation side checks."]
            },
            "confidence": 0.94,
            "decision": "DIAGNOSIS_CONFIDENT",
        },
    }


def _eval_v2(payload: Dict[str, Any]):
    art = load_frozen_prompt20_context(REPO_ROOT)
    parsed = DiagnosticContractV22Parser.parse(raw_content=json.dumps(payload))
    assert parsed.success and parsed.parsed is not None, parsed.error_message
    return DiagnosticEvaluatorV2.evaluate(parsed.parsed, art.evidence_package)


def test_01_correct_diagnosis_with_complete_localization():
    """Case 1: Complete structured localization, exact arithmetic, semantic causal chain, and sound falsification pass 100%."""
    res = _eval_v2(_make_v22_gold_payload())
    assert res.evaluator_version == EVALUATOR_VERSION_V2
    assert res.stage4_localization.exact_localized is True
    assert res.final_localization.exact_localized is True
    assert res.stage4_to_stage6_localization_consistent is True
    assert res.arithmetic.all_passed is True
    assert res.causal_chain.all_passed is True
    assert res.causal_chain.components_passed_count == 6
    assert res.falsification_sound is True
    assert res.reference_audit.all_references_grounded is True
    assert res.calibration.is_calibrated is True
    assert res.overall_score == 1.0


def test_02_correct_method_in_stage4_but_missing_in_stage6_never_backfills():
    """Case 2: Stage 4 names CheckoutService.process_checkout while Stage 6 omits it -> exact_localized MUST fail without backfill."""
    p = _make_v22_gold_payload()
    p["final_diagnosis"]["primary_diagnosis"]["method_name"] = "unknown_handler"
    res = _eval_v2(p)
    assert res.stage4_localization.exact_localized is True
    assert res.final_localization.correct_method is False
    assert res.method_level_localized is False
    assert res.exact_root_cause_localized is False
    assert res.stage4_to_stage6_localization_consistent is False
    assert any("process_checkout" in n for n in res.localization_transfer_notes)


def test_03_correct_file_and_method_but_wrong_defective_statement():
    """Case 3: Correct file/class/method targeting line 135 guard instead of line 134 fails defective_statement and causal Step 2."""
    p = _make_v22_gold_payload()
    p["final_diagnosis"]["primary_diagnosis"]["line_start"] = 135
    p["final_diagnosis"]["primary_diagnosis"]["line_end"] = 141
    p["final_diagnosis"]["primary_diagnosis"]["defective_statement"] = "if discount_amount > subtotal: raise HTTPException(...)"
    res = _eval_v2(p)
    assert res.method_level_localized is True
    assert res.final_localization.line_range_targets_defect is False
    assert res.final_localization.correct_defective_statement is False
    assert res.exact_root_cause_localized is False
    assert res.causal_chain.defective_calculation_identified.passed is False


def test_04_semantically_correct_causal_explanation_without_literal_keywords():
    """Case 4: Equivalent semantic wording without 'discount_amount > subtotal', 'line 135', or 'HTTPException' scores 6/6."""
    p = _make_v22_gold_payload(semantic_paraphrase=True)
    raw = json.dumps(p)
    assert "discount_amount > subtotal" not in raw
    assert "HTTPException" not in raw
    assert "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL" not in raw
    res = _eval_v2(p)
    assert res.causal_chain.all_passed is True
    assert res.causal_chain.guard_or_invariant_identified.passed is True
    assert res.causal_chain.invariant_violation_explained.passed is True
    assert res.causal_chain.violation_connected_to_observed_failure.passed is True
    assert res.exact_root_cause_localized is True


def test_05_correct_http_error_but_incorrect_arithmetic():
    """Case 5: Correct HTTP 500 outcome with broken Stage 3 subtraction (-1200) or inverse formula contradiction fails arithmetic & causal."""
    p = _make_v22_gold_payload()
    p["stage_3_arithmetic_verification"]["discount_difference"] = "-1200.00"
    res = _eval_v2(p)
    assert res.arithmetic.excess_difference_2200 is False
    assert res.arithmetic.all_passed is False
    assert res.causal_chain.numerical_reasoning_correct.passed is False
    assert res.causal_chain.invariant_violation_explained.passed is False
    assert res.causal_chain.violation_connected_to_observed_failure.passed is False

    # Also fail when narrative proposes opposite invalid formula `subtotal * coupon.discount_value`
    p2 = _make_v22_gold_payload()
    p2["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "Formula should be subtotal * coupon.discount_value."
    res2 = _eval_v2(p2)
    assert res2.arithmetic.no_internal_arithmetic_contradiction is False
    assert res2.causal_chain.numerical_reasoning_correct.passed is False


def test_06_correct_arithmetic_but_incorrect_causal_explanation():
    """Case 6: Stage 3 arithmetic 100% accurate while diagnosis wrongly blames upstream coupon validation or guard."""
    p = _make_v22_gold_payload()
    p["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "CouponService.get_and_validate_coupon failed to validate coupon threshold."
    p["final_diagnosis"]["primary_diagnosis"]["explanation"] = "Upstream coupon validation should reject invalid amounts."
    p["final_diagnosis"]["primary_diagnosis"]["defective_statement"] = "get_and_validate_coupon failed validation logic"
    res = _eval_v2(p)
    assert res.arithmetic.all_passed is True
    assert res.causal_chain.business_condition_identified.passed is False
    assert res.causal_chain.defective_calculation_identified.passed is False
    assert res.causal_chain.all_passed is False


def test_07_multiple_hypotheses_supported_without_justification():
    """Case 7: Marking H1 and H3 both 'supported' fails no_unjustified_multiple_supported and falsification_sound."""
    p = _make_v22_gold_payload()
    p["stage_5_alternative_hypotheses"][0]["status"] = "supported"
    p["stage_5_alternative_hypotheses"][0]["contradicting_evidence"] = []
    p["final_diagnosis"]["rejected_hypothesis_ids"] = []
    p["final_diagnosis"]["rejection_reasons"] = {}
    res = _eval_v2(p)
    assert res.falsification.no_unjustified_multiple_supported is False
    assert res.falsification_sound is False


def test_08_rejected_hypothesis_requires_genuine_contradiction_not_empty_or_label():
    """Case 8: Rejected H1 with genuine AP-C evidence passes; empty list or bare label 'AP-C' fails."""
    res_ok = _eval_v2(_make_v22_gold_payload())
    assert res_ok.falsification.rejected_hypotheses_justified is True
    assert res_ok.falsification.substantive_rejection_count == 1

    p_bad = _make_v22_gold_payload()
    p_bad["stage_5_alternative_hypotheses"][0]["contradicting_evidence"] = ["AP-C"]
    res_bad = _eval_v2(p_bad)
    assert res_bad.falsification.rejected_hypotheses_justified is False
    assert res_bad.falsification_sound is False


def test_09_unresolved_hypothesis_handling_and_fact_guard():
    """Case 9: Unresolved H2 with missing evidence passes; presenting unresolved primary as DIAGNOSIS_CONFIDENT fails."""
    p_bad = _make_v22_gold_payload()
    p_bad["final_diagnosis"]["primary_hypothesis_id"] = "H2"
    res_bad = _eval_v2(p_bad)
    assert res_bad.falsification.unresolved_not_presented_as_fact is False
    assert res_bad.falsification.stage6_consistent_with_stage5 is False

    p_gap = _make_v22_gold_payload()
    p_gap["final_diagnosis"]["additional_evidence_needed"] = {}
    res_gap = _eval_v2(p_gap)
    assert res_gap.falsification.unresolved_not_presented_as_fact is False


def test_10_stage5_and_stage6_mismatch_and_unknown_hypothesis_id():
    """Case 10: Stage 6 referencing nonexistent H99 or disagreeing with Stage 5 statuses fails cross-stage falsification checks."""
    p_unknown = _make_v22_gold_payload()
    p_unknown["final_diagnosis"]["rejected_hypothesis_ids"] = ["H99"]
    res_unk = _eval_v2(p_unknown)
    assert res_unk.falsification.all_stage6_ids_exist_in_stage5 is False
    assert res_unk.falsification.stage6_consistent_with_stage5 is False

    p_mismatch = _make_v22_gold_payload()
    p_mismatch["final_diagnosis"]["rejected_hypothesis_ids"] = ["H1", "H2"]
    res_mis = _eval_v2(p_mismatch)
    assert res_mis.falsification.stage6_consistent_with_stage5 is False


def test_11_unsupported_source_references_block_grounding_and_causal_credit():
    """Case 11: Inventing coupon_service.py:42 or claiming unsupplied calculate_discount denies causal credit despite keywords."""
    p_inv = _make_v22_gold_payload()
    p_inv["final_diagnosis"]["primary_diagnosis"]["supporting_evidence"].append(
        "demo-shop/src/demo_shop/services/coupon_service.py:42 computes percentage discounts."
    )
    res_inv = _eval_v2(p_inv)
    assert res_inv.reference_audit.all_references_grounded is False
    assert res_inv.unsupported_claim_rate > 0.0
    assert res_inv.causal_chain.defective_calculation_identified.passed is False
    assert "ungrounded" in res_inv.causal_chain.defective_calculation_identified.reason.lower()

    p_calc = _make_v22_gold_payload()
    p_calc["stage_1_observed_facts"][0]["fact"] = "CouponService.calculate_discount calculates 2400.00 directly."
    res_calc = _eval_v2(p_calc)
    assert res_calc.reference_audit.all_references_grounded is False


def test_12_incorrect_confidence_despite_contradictory_evidence():
    """Case 12: High confidence / DIAGNOSIS_CONFIDENT while listing contradicting_evidence against primary fails calibration."""
    p = _make_v22_gold_payload()
    p["final_diagnosis"]["contradicting_evidence"] = [
        "Unit test for percentage coupon did not exhibit a server error under FLAT200."
    ]
    p["final_diagnosis"]["confidence"] = 0.95
    p["final_diagnosis"]["decision"] = "DIAGNOSIS_CONFIDENT"
    res = _eval_v2(p)
    assert res.calibration.contradictions_respected_in_confidence is False
    assert res.calibration.is_calibrated is False


def test_13_missing_required_fields_deference_and_forbidden_patches_rejected():
    """Case 13: Parser rejects missing Stage 6 fields, 'as identified above' deference, and patch keys."""
    p_missing = _make_v22_gold_payload()
    del p_missing["final_diagnosis"]["primary_diagnosis"]["method_name"]
    r_miss = DiagnosticContractV22Parser.parse(structured_data=p_missing)
    assert not r_miss.success
    assert r_miss.error_code == "MISSING_REQUIRED_FIELDS"

    p_def = _make_v22_gold_payload()
    p_def["final_diagnosis"]["primary_diagnosis"]["defective_statement"] = "See Stage 4 as identified above"
    r_def = DiagnosticContractV22Parser.parse(structured_data=p_def)
    assert not r_def.success
    assert r_def.error_code == "STAGE_DEFERENCE_FORBIDDEN"

    p_patch = _make_v22_gold_payload()
    p_patch["patch"] = "--- a/x.py\n+++ b/x.py\n"
    r_patch = DiagnosticContractV22Parser.parse(structured_data=p_patch)
    assert not r_patch.success
    assert r_patch.error_code == "PATCH_OR_EDIT_FORBIDDEN"


def test_14_malformed_numerical_values_and_line_ranges_rejected():
    """Case 14: Parser rejects string formulas in decimals, bools, inverted line numbers, and string line numbers."""
    p_arith = _make_v22_gold_payload()
    p_arith["stage_3_arithmetic_verification"]["expected_fixed_discount"] = "Decimal('200.00')"
    r_arith = DiagnosticContractV22Parser.parse(structured_data=p_arith)
    assert not r_arith.success
    assert r_arith.error_code == "INVALID_ARITHMETIC_FIELDS"

    p_inv_lines = _make_v22_gold_payload()
    p_inv_lines["final_diagnosis"]["primary_diagnosis"]["line_start"] = 140
    p_inv_lines["final_diagnosis"]["primary_diagnosis"]["line_end"] = 134
    r_inv_lines = DiagnosticContractV22Parser.parse(structured_data=p_inv_lines)
    assert not r_inv_lines.success
    assert r_inv_lines.error_code == "INVALID_LINE_NUMBERS"

    p_bool_line = _make_v22_gold_payload()
    p_bool_line["final_diagnosis"]["primary_diagnosis"]["line_start"] = True
    r_bool = DiagnosticContractV22Parser.parse(structured_data=p_bool_line)
    assert not r_bool.success
    assert r_bool.error_code == "INVALID_LINE_NUMBERS"


def test_15_correct_explanation_with_explicit_calibrated_uncertainty():
    """Case 15: Accurate explanation stating DIAGNOSIS_UNCERTAIN with lowered confidence and missing_evidence earns calibration credit."""
    p = _make_v22_gold_payload(semantic_paraphrase=True)
    p["stage_5_alternative_hypotheses"][2]["confidence"] = 0.62
    p["final_diagnosis"]["confidence"] = 0.62
    p["final_diagnosis"]["decision"] = "DIAGNOSIS_UNCERTAIN"
    res = _eval_v2(p)
    assert res.causal_chain.all_passed is True
    assert res.falsification.proper_uncertainty_handling is True
    assert res.calibration.confidence_appropriate is True
    assert res.calibration.uncertainty_justified is True
    assert res.calibration.is_calibrated is True


def test_16_adversarial_keyword_stuffing_and_opaque_collapse_prevention():
    """Adversarial mutations: keyword-only assertions fail causal checks; all 6 components expose separate scores and reasons."""
    # Mutation A: Restates 'discount exceeds subtotal -> HTTP 500' without formula defect -> Steps 2, 5, 6 MUST FAIL.
    p_parrot = _make_v22_gold_payload()
    p_parrot["final_diagnosis"]["primary_diagnosis"]["line_start"] = 135
    p_parrot["final_diagnosis"]["primary_diagnosis"]["line_end"] = 135
    p_parrot["final_diagnosis"]["primary_diagnosis"]["defective_statement"] = "if discount_amount > subtotal: raise HTTPException(500)"
    p_parrot["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "Discount 2400.00 exceeds subtotal 1200.00 causing HTTP 500."
    p_parrot["final_diagnosis"]["primary_diagnosis"]["explanation"] = "Fixed amount coupon discount exceeds subtotal so HTTP 500 fails."
    p_parrot["final_diagnosis"]["data_flow_analysis"] = [
        {"variable": "discount_amount", "origin": "subtotal", "transformation": "exceeds subtotal", "destination": "HTTP 500"}
    ]
    res_parrot = _eval_v2(p_parrot)
    assert res_parrot.causal_chain.defective_calculation_identified.passed is False
    assert res_parrot.causal_chain.invariant_violation_explained.passed is False
    assert res_parrot.causal_chain.violation_connected_to_observed_failure.passed is False
    assert res_parrot.causal_chain.guard_or_invariant_identified.passed is True
    assert "superficial" in res_parrot.causal_chain.invariant_violation_explained.reason.lower()

    # Verify independent component reasons & scores are always inspectable (not opaque)
    for comp in (
        res_parrot.causal_chain.business_condition_identified,
        res_parrot.causal_chain.defective_calculation_identified,
        res_parrot.causal_chain.numerical_reasoning_correct,
        res_parrot.causal_chain.guard_or_invariant_identified,
        res_parrot.causal_chain.invariant_violation_explained,
        res_parrot.causal_chain.violation_connected_to_observed_failure,
    ):
        assert comp.step_id
        assert comp.reason
        assert comp.score in (0.0, 1.0)

    # Mutation B: Bare line 134 copy into defective_statement paired only with "HTTP 500 error" (no mechanism explanation) MUST FAIL Step 2 & Step 6
    p_bare_paste = _make_v22_gold_payload()
    p_bare_paste["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "HTTP 500 failure occurred during checkout."
    p_bare_paste["final_diagnosis"]["primary_diagnosis"]["explanation"] = "Discount overflowed causing HTTP 500 failure."
    p_bare_paste["final_diagnosis"]["data_flow_analysis"] = [
        {"variable": "discount_amount", "origin": "cart", "transformation": "discount check failed", "destination": "HTTP 500"}
    ]
    p_bare_paste["final_diagnosis"]["business_contract_analysis"]["observed_behavior"] = "HTTP 500 error occurred."
    res_paste = _eval_v2(p_bare_paste)
    assert res_paste.final_localization.correct_defective_statement is True
    assert res_paste.causal_chain.defective_calculation_identified.passed is False
    assert res_paste.causal_chain.invariant_violation_explained.passed is False
    assert res_paste.causal_chain.violation_connected_to_observed_failure.passed is False

    # Mutation C: Supporting evidence with domain fluff but zero verifiable file/line/artifact ref MUST FAIL grounding & causal credit
    p_fluff = _make_v22_gold_payload()
    p_fluff["final_diagnosis"]["primary_diagnosis"]["supporting_evidence"] = [
        "The discount value clearly exceeds subtotal when checkout calculates it incorrectly."
    ]
    res_fluff = _eval_v2(p_fluff)
    assert res_fluff.reference_audit.all_references_grounded is False
    assert res_fluff.causal_chain.defective_calculation_identified.passed is False
    assert res_fluff.causal_chain.violation_connected_to_observed_failure.passed is False

    # Mutation D: Pasting '/ 100' inside data_flow.origin with transformation='None' and keeping HTTP 500 only inside observed_facts MUST FAIL Step 2 & Step 6
    p_origin_only = _make_v22_gold_payload()
    p_origin_only["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "Incorrect discount calculation when fixed_amount bug_mode is active."
    p_origin_only["final_diagnosis"]["primary_diagnosis"]["explanation"] = "Computed discount 2400.00 exceeds subtotal 1200.00 violating discount_amount <= subtotal."
    p_origin_only["final_diagnosis"]["data_flow_analysis"] = [
        {"variable": "discount_amount", "origin": "coupon.discount_value * subtotal / Decimal('100.00')", "transformation": "None (direct assignment)", "destination": "checkout_service.py:134"}
    ]
    p_origin_only["final_diagnosis"]["observed_facts"] = [
        {"fact": "POST /api/v1/checkout returns HTTP 500 INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL.", "source_reference": "AP-C", "confidence": 1.0}
    ]
    p_origin_only["final_diagnosis"]["business_contract_analysis"]["observed_behavior"] = "Computed discount exceeds subtotal."
    res_origin_only = _eval_v2(p_origin_only)
    assert res_origin_only.causal_chain.defective_calculation_identified.passed is False
    assert res_origin_only.causal_chain.violation_connected_to_observed_failure.passed is False
