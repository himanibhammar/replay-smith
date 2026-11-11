"""Deterministic tests for v2.2 prompt revision and read-only historical Prompt 21/22 post-hoc re-evaluation."""

import hashlib
import json
from pathlib import Path

from replaysmith.engine.repair.diagnostic import (
    CONTRACT_VERSION_V22,
    DiagnosticProtocol,
    PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
    PROMPT20_EXPECTED_USER_PROMPT_SHA256,
    V22_PROMPT_VERSION,
    build_protocol_prompts,
    build_v22_protocol_prompts,
    evaluate_historical_manifest_posthoc,
    load_frozen_prompt20_context,
    run_posthoc_reevaluation,
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_v22_prompt_revision_non_leakage_context_identity_and_baseline_preservation():
    """Verify v2.2 prompt preserves frozen Prompt 20 context, forbids leaks, and keeps Prompt 20/21 digests intact."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)

    p1 = build_protocol_prompts(DiagnosticProtocol.ONE_SHOT_BASELINE, frozen)
    p2 = build_protocol_prompts(DiagnosticProtocol.STRUCTURED_DIAGNOSIS, frozen)
    assert p1.user_prompt_sha256 == PROMPT20_EXPECTED_USER_PROMPT_SHA256
    assert p1.combined_prompt_sha256 == PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
    assert p2.combined_prompt_sha256 == "fdc2d7bbf78b4feb3c8915f4f4d07cc9c8d5217fccaf42c82e19a7e1425f1c48"

    v22 = build_v22_protocol_prompts(frozen)
    assert v22.prompt_version == V22_PROMPT_VERSION
    assert v22.contract_version == CONTRACT_VERSION_V22
    assert v22.context_sha256 == PROMPT20_EXPECTED_CONTEXT_SHA256
    assert frozen.context_text in v22.user_prompt
    verify_no_ground_truth_leak(v22.system_prompt)
    verify_no_ground_truth_leak(v22.user_prompt)
    verify_a_plus_exclusions(v22.user_prompt)

    for required_field in (
        "file_path",
        "class_name",
        "method_name",
        "line_start",
        "line_end",
        "defective_statement",
        "mechanism",
        "supporting_evidence",
        "compatible_hypothesis_ids",
        "operation_expression",
        "unresolved",
        "rejection_reasons",
        "additional_evidence_needed",
    ):
        assert required_field in v22.system_prompt
    assert v22.estimated_total_tokens < 6500


def test_posthoc_reevaluation_no_backfill_and_four_way_failure_attribution():
    """Verify read-only post-hoc re-evaluation separates model, schema, evaluator, and reasoning errors without backfill."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)

    # Synthetic historical v2.1 manifest: Stage 4 has CheckoutService.process_checkout, Stage 6 omits symbol
    # and paraphrases overflow semantically (tripping historical v1.9 step_5_guard_raises_failure=False).
    synthetic_manifest = {
        "experiment_id": "synthetic_p2_eval_01",
        "suite_id": "synthetic_suite",
        "model_identifier": "qwen2.5-coder:14b-instruct-q4_K_M",
        "protocol": "PROTOCOL_2_STRUCTURED",
        "outcome": "DIAGNOSIS_VALID",
        "ground_truth_evaluation": {
            "root_cause_localization": {
                "score": 0.6667,
                "subchecks": {"correct_file": True, "correct_symbol": False, "correct_defective_statement": True},
            },
            "causal_chain_6step": {
                "score": 0.8333,
                "subchecks": {
                    "step_1_fixed_amount_coupon": True,
                    "step_2_value_200": True,
                    "step_3_treated_as_percentage": True,
                    "step_4_produces_2400_on_1200": True,
                    "step_5_guard_raises_failure": False,
                    "step_6_guard_is_not_defect": True,
                },
            },
            "evidence_grounding": {"score": 0.75},
            "reference_audit": {"invented_references": [], "unsupported_claims": []},
            "exact_root_cause_localized": False,
            "method_level_localized": False,
            "complete_causal_chain_score": 0.8333,
            "complete_causal_chain_correct": False,
            "contradiction_handling_meaningful": False,
            "contradiction_detection_score": 0.25,
            "unsupported_claim_rate": 0.0,
            "is_calibrated": False,
            "confidence_calibration_error": 0.0666,
        },
        "protocol_evaluation": {
            "arithmetic_accuracy_score": 0.8571,
            "intermediate_to_final_consistency_score": 0.75,
            "stage5_meaningful_contradiction": False,
            "protocol_unsupported_claim_rate": 0.0,
            "protocol_invented_references": [],
            "protocol_unsupported_claims": [],
        },
        "parsed_structured": {
            "stage_1_observed_facts": [
                {
                    "fact": "FLAT200 fixed_amount 200.00 computed 2400.00 on 1200.00.",
                    "source_reference": "AP-C",
                    "observation_kind": "runtime_observed",
                    "confidence": 1.0,
                }
            ],
            "stage_2_business_contract": {
                "discount_type_meaning": "fixed_amount vs percentage",
                "discount_value_meaning": "nominal value",
                "fixed_amount_rule": "Flat currency reduction equal to 200.00.",
                "percentage_rule": "subtotal * discount_value / 100",
                "violated_invariant": "discount_amount <= subtotal",
                "evidence_references": ["models/coupon.py"],
            },
            "stage_3_arithmetic_verification": {
                "subtotal_observed": "1200.00",
                "discount_value_observed": "200.00",
                "discount_type_observed": "fixed_amount",
                "expected_fixed_discount": "200.00",
                "observed_computed_discount": "2400.00",
                "discount_difference": "2200.00",
                "observed_exceeds_subtotal": True,
                "explaining_mathematical_operation": "(subtotal * discount_value) / Decimal('100.00') = 2400.00",
                "derived_calculation_notes": [],
            },
            "stage_4_source_localization": {
                "file_path": "demo-shop/src/demo_shop/services/checkout_service.py",
                "class_name": "CheckoutService",
                "method_name": "process_checkout",
                "defective_expression": "(subtotal * coupon.discount_value) / Decimal('100.00')",
                "relevant_source_line": "134",
                "calculation_vs_guard_distinction": "Line 134 is faulty calculation; guard checks subtotal.",
            },
            "stage_5_alternative_hypotheses": [
                {
                    "hypothesis_id": "H1",
                    "hypothesis": "Bad coupon data",
                    "category": "coupon_data",
                    "supporting_evidence": ["models/coupon.py"],
                    "contradicting_evidence": [],
                    "status": "supported",
                    "needed_evidence_if_unresolved": [],
                },
                {
                    "hypothesis_id": "H2",
                    "hypothesis": "Upstream validation bug",
                    "category": "upstream_validation",
                    "supporting_evidence": ["checkout_service.py:120"],
                    "contradicting_evidence": [],
                    "status": "unresolved",
                    "needed_evidence_if_unresolved": ["body"],
                },
                {
                    "hypothesis_id": "H3",
                    "hypothesis": "Checkout arithmetic bug",
                    "category": "checkout_arithmetic",
                    "supporting_evidence": ["checkout_service.py:134"],
                    "contradicting_evidence": [],
                    "status": "supported",
                    "needed_evidence_if_unresolved": [],
                },
            ],
            "final_diagnosis": {
                "observed_facts": [{"fact": "2400.00 exceeds 1200.00.", "source_reference": "AP-C", "confidence": 1.0}],
                "data_flow_analysis": [
                    {
                        "variable": "discount_amount",
                        "origin": "coupon.discount_value=200.00, subtotal=1200.00",
                        "transformation": "(subtotal * discount_value) / Decimal('100.00') -> 2400.00",
                        "destination": "subtotal invariant",
                    }
                ],
                "candidate_root_causes": [
                    {
                        "location": "checkout_service.py:134",
                        "mechanism": "Percentage scaling on fixed_amount",
                        "supporting_evidence": ["checkout_service.py:134"],
                        "contradicting_evidence": [],
                        "confidence": 0.9,
                    }
                ],
                "primary_diagnosis": {
                    "location": "checkout_service.py:134",
                    "mechanism": "Percentage scaling applied to fixed_amount coupon.",
                    "explanation": "Applying percentage formula gives 2400.00 which exceeds subtotal 1200.00, violating discount_amount <= subtotal and causing an internal server error.",
                    "confidence": 0.9,
                },
                "business_contract_analysis": {
                    "expected_behavior": "Flat currency discount 200.00",
                    "observed_behavior": "Applies percentage math leading to checkout failure.",
                    "violated_invariant": "discount_amount <= subtotal",
                },
                "missing_evidence": [],
                "decision": "DIAGNOSIS_CONFIDENT",
            },
        },
    }

    ev = evaluate_historical_manifest_posthoc(synthetic_manifest, frozen.evidence_package)
    assert "final_diagnosis.primary_diagnosis.method_name" in ev.missing_v22_fields
    assert ev.posthoc_v2_scores["final_method_identified"] is False
    assert ev.posthoc_v2_scores["final_exact_localized"] is False
    assert ev.posthoc_v2_scores["stage4_symbol_captured"] is True
    assert ev.posthoc_v2_scores["stage4_to_stage6_method_consistent"] is False
    assert ev.posthoc_v2_scores["semantic_6step_complete"] is True
    assert ev.posthoc_v2_scores["multi_supported_without_justification"] is True
    assert ev.schema_failures
    assert ev.evaluator_failures
    assert ev.genuine_reasoning_failures


def test_posthoc_historical_p21_and_p22_suites_immutable_and_auditable():
    """Run post-hoc analysis on persisted Prompt 21/22 suites if present without mutating any historical byte."""
    suite_paths = [
        REPO_ROOT / "storage/workflows/repair/diagnostic_suites/diag_p21_suite_20261111T065348_e59453.json",
        REPO_ROOT / "storage/workflows/repair/diagnostic_suites/diag_p22_suite_20261111T085024_0e6c47.json",
        REPO_ROOT / "storage/workflows/repair/diagnostic_suites/diag_p22_p2_suite_20261111T120800_db466f.json",
    ]
    if not all(p.exists() for p in suite_paths):
        return

    before_hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in suite_paths}
    report = run_posthoc_reevaluation(REPO_ROOT, suite_paths)
    after_hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in suite_paths}

    assert before_hashes == after_hashes
    assert report.total_runs_audited == 30
    assert len(report.per_cohort_summary) == 6
    assert all(r.posthoc_v2_scores.get("final_exact_localized") in (False, None) for r in report.per_run_evaluations)
    # P1 cohorts must keep Stage 3/5/method N/A cleanly (never numeric zero!)
    for p1_key, summary in report.per_cohort_summary.items():
        if p1_key.endswith("PROTOCOL_1_ONE_SHOT"):
            assert summary["multi_supported_errors"] == "N/A"
            assert summary["contradiction_sound_stage5"] == "N/A"
            assert summary["stage4_to_stage6_method_consistent_valid"] == "N/A"
