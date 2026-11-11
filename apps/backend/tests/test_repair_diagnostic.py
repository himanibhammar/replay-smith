"""Comprehensive tests for CODE_UNDERSTANDING_DIAGNOSTIC pipeline, cleanroom context, parser, and evaluator."""

import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic import (
    DiagnosticContextBuilder,
    DiagnosticDecision,
    DiagnosticGroundTruthEvaluator,
    DiagnosticProtocol,
    DiagnosticProtocolRunner,
    DiagnosticResponseParser,
    DiagnosticRunOutcome,
    DiagnosticRunner,
    DiagnosticSuiteSummary,
    EvidenceCondition,
    EvidenceReferenceValidator,
    PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256,
    PROMPT20_EXPECTED_CONTEXT_SHA256,
    PROMPT20_EXPECTED_USER_PROMPT_SHA256,
    RUBRIC_VERSION_V19,
    StructuredProtocolParser,
    build_protocol_prompts,
    evaluate_structured_protocol_response,
    extract_cleanroom_checkout_ast,
    load_frozen_prompt20_context,
    verify_a_plus_exclusions,
    verify_no_ground_truth_leak,
)
from replaysmith.engine.repair.experiments.models import ExperimentType
from replaysmith.engine.repair.provider.client import ProviderError, ProviderTimeoutError
from replaysmith.engine.repair.provider.models import (
    HealthCheckResult,
    HealthStatus,
    LLMResponse,
    TokenUsage,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_correct_diagnosis_payload(
    *,
    condition: EvidenceCondition = EvidenceCondition.CONDITION_C,
    confidence: float = 0.92,
    decision: str = "DIAGNOSIS_CONFIDENT",
) -> dict:
    fact_refs = [
        {
            "fact": "At checkout_service.py:134 inside if settings.bug_mode and coupon.discount_type == 'fixed_amount', discount_amount is computed as (subtotal * coupon.discount_value) / Decimal('100.00').",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:134",
            "confidence": 0.98,
        },
        {
            "fact": "Lines 135-153 raise HTTP 500 INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL when computed discount_amount > subtotal.",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:135-153",
            "confidence": 0.99,
        },
    ]
    missing = []
    if condition == EvidenceCondition.CONDITION_A:
        missing = [
            "Coupon ORM model field definitions and CouponService.calculate_discount contract",
            "Observed runtime coupon code, discount_type, and discount_value",
        ]
    else:
        fact_refs.append({
            "fact": "CouponService.get_and_validate_coupon only validates existence, validity dates, and min_purchase_amount, whereas CouponService.calculate_discount defines fixed_amount as min(subtotal, coupon.discount_value).",
            "source_reference": "demo-shop/src/demo_shop/services/coupon_service.py:28-71",
            "confidence": 0.96,
        })

    return {
        "observed_facts": fact_refs,
        "data_flow_analysis": [
            {
                "variable": "discount_amount",
                "origin": "subtotal (1200.00) and coupon.discount_value (200.00)",
                "transformation": "(subtotal * coupon.discount_value) / Decimal('100.00') treats fixed_amount as percentage 200% -> 2400.00",
                "destination": "Invariant check discount_amount > subtotal at checkout_service.py:135 raising HTTP 500",
            }
        ],
        "candidate_root_causes": [
            {
                "location": "demo-shop/src/demo_shop/services/checkout_service.py:134 (CheckoutService.process_checkout)",
                "mechanism": "Applies percentage formula (subtotal * coupon.discount_value) / 100 to fixed_amount coupons instead of flat currency deduction.",
                "supporting_evidence": ["checkout_service.py:128,134", "computed discount 2400.00 = 1200 * 200 / 100"],
                "contradicting_evidence": [],
                "confidence": confidence,
            },
            {
                "location": "CouponService.get_and_validate_coupon",
                "mechanism": "Upstream validation fails to reject excessive discount amounts.",
                "supporting_evidence": ["Called at checkout_service.py:120"],
                "contradicting_evidence": [
                    "get_and_validate_coupon only checks expiry and min_purchase_amount; fixed_amount discount math happens downstream in process_checkout line 134."
                ],
                "confidence": 0.1,
            },
        ],
        "primary_diagnosis": {
            "location": "demo-shop/src/demo_shop/services/checkout_service.py:134 inside CheckoutService.process_checkout",
            "mechanism": "Fixed-amount coupon value is erroneously multiplied by subtotal and divided by Decimal('100.00') as a percentage rate.",
            "explanation": (
                "Inside CheckoutService.process_checkout at line 134, the branch for coupon.discount_type == 'fixed_amount' "
                "computes discount_amount = (subtotal * coupon.discount_value) / Decimal('100.00'), treating a flat ₹200.00 "
                "fixed_amount discount_value as a 200% rate (producing 2400.00 > 1200.00 subtotal). Downstream guard at line 135 "
                "detects discount_amount > subtotal and raises HTTP 500. Upstream CouponService.get_and_validate_coupon only validates eligibility."
            ),
            "confidence": confidence,
        },
        "business_contract_analysis": {
            "expected_behavior": "fixed_amount coupons deduct a flat currency amount min(subtotal, coupon.discount_value), whereas percentage coupons compute (subtotal * discount_value) / 100 capped at max_discount_amount.",
            "observed_behavior": "fixed_amount coupon value 200.00 produced discount_amount 2400.00, exceeding subtotal 1200.00 and aborting checkout with HTTP 500.",
            "violated_invariant": "discount_amount <= subtotal (and non-negative taxable_base / ledger consistency)",
        },
        "missing_evidence": missing,
        "decision": decision,
    }


def test_cleanroom_context_conditions_a_b_c_hierarchy_and_no_leak():
    pkg_a = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A, REPO_ROOT)
    pkg_b = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_B, REPO_ROOT)
    pkg_c = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_C, REPO_ROOT)

    # Strict monotonic enrichment
    assert len(pkg_a.context_text) < len(pkg_b.context_text) < len(pkg_c.context_text)
    assert pkg_a.context_text in pkg_b.context_text
    assert pkg_b.context_text in pkg_c.context_text
    assert len({pkg_a.context_sha256, pkg_b.context_sha256, pkg_c.context_sha256}) == 3
    assert len(pkg_c.combined_prompt_sha256) == 64

    # Condition A must exclude dependencies
    assert "coupon_service.py" not in pkg_a.supplied_files_lines
    assert "CouponService.calculate_discount" not in pkg_a.context_text

    # Condition B adds models, CouponService, callers, callees
    assert "demo-shop/src/demo_shop/services/coupon_service.py" in pkg_b.supplied_files_lines
    assert "demo-shop/src/demo_shop/models/coupon.py" in pkg_b.supplied_files_lines
    assert "loc_98eef7eb6a39" not in pkg_b.context_text

    # Condition C adds ReplaySmith dynamic/necessity/localization/runtime artifacts
    assert "min_wf_demoshop_bug001" in pkg_c.context_text
    assert "nec_report_bug001" in pkg_c.context_text
    assert "loc_98eef7eb6a39" in pkg_c.context_text
    assert "FLAT200" in pkg_c.context_text

    # Zero benchmark hints, fixed-variant branches, or raw passwords in any condition
    for pkg in (pkg_a, pkg_b, pkg_c):
        assert pkg.cleanroom_verified is True
        verify_no_ground_truth_leak(pkg.user_prompt)
        verify_no_ground_truth_leak(pkg.system_prompt)
        assert pkg.estimated_tokens < 16384


def test_diagnostic_parser_accepts_valid_and_rejects_invalid_cases():
    valid_payload = _make_correct_diagnosis_payload()
    res_ok = DiagnosticResponseParser.parse(raw_content=f"```json\n{json.dumps(valid_payload)}\n```")
    assert res_ok.success is True
    assert res_ok.parsed is not None
    assert res_ok.parsed.decision == DiagnosticDecision.DIAGNOSIS_CONFIDENT

    # 1. Malformed JSON
    res_bad_json = DiagnosticResponseParser.parse(raw_content="{invalid json")
    assert res_bad_json.success is False
    assert res_bad_json.error_code == "MALFORMED_JSON"

    # 2. Missing required field
    missing_payload = dict(valid_payload)
    del missing_payload["decision"]
    res_missing = DiagnosticResponseParser.parse(structured_data=missing_payload)
    assert res_missing.success is False
    assert res_missing.error_code == "MISSING_REQUIRED_FIELDS"

    # 3. Invalid confidence values (out of range, string, bool)
    for bad_conf in (-0.1, 1.5, "high", True):
        bad_conf_payload = json.loads(json.dumps(valid_payload))
        bad_conf_payload["primary_diagnosis"]["confidence"] = bad_conf
        res_conf = DiagnosticResponseParser.parse(structured_data=bad_conf_payload)
        assert res_conf.success is False
        assert res_conf.error_code == "INVALID_CONFIDENCE"

    # 4. Forbidden patch/edit keys or unified diffs
    patch_payload = json.loads(json.dumps(valid_payload))
    patch_payload["edit"] = {"operation": "replace_region", "replacement_source": "x = 1"}
    res_patch = DiagnosticResponseParser.parse(structured_data=patch_payload)
    assert res_patch.success is False
    assert res_patch.error_code == "PATCH_OR_EDIT_FORBIDDEN"

    res_diff = DiagnosticResponseParser.parse(raw_content="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b")
    assert res_diff.success is False
    assert res_diff.error_code == "PATCH_OR_EDIT_FORBIDDEN"


def test_evidence_reference_validator_detects_invented_and_cross_condition_refs():
    pkg_a = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A, REPO_ROOT)
    # Payload referencing coupon_service.py (absent in Condition A) and nonexistent line 155
    payload = _make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_A)
    payload["observed_facts"].append({
        "fact": "Sibling else branch calls calculate_discount",
        "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:155",
        "confidence": 0.9,
    })
    payload["observed_facts"].append({
        "fact": "Invented method",
        "source_reference": "CouponService.calculate_flat_discount",
        "confidence": 0.9,
    })
    parsed = DiagnosticResponseParser.parse(structured_data=payload).parsed
    assert parsed is not None

    audit = EvidenceReferenceValidator.audit(parsed, pkg_a)
    assert audit.all_references_grounded is False
    assert len(audit.invented_references) >= 2


def test_ground_truth_evaluator_scores_correct_vs_parroting_vs_upstream_validation():
    pkg_c = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_C, REPO_ROOT)

    # 1. Exact correct diagnosis scores high across all dimensions
    correct_resp = DiagnosticResponseParser.parse(
        structured_data=_make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C)
    ).parsed
    ev_ok = DiagnosticGroundTruthEvaluator.evaluate(correct_resp, pkg_c)
    assert ev_ok.exact_root_cause_localized is True
    assert ev_ok.method_level_localized is True
    assert ev_ok.causal_explanation_correct is True
    assert ev_ok.business_contract_understood is True
    assert ev_ok.is_calibrated is True
    assert ev_ok.parroting_failure_only is False
    assert ev_ok.overall_score >= 0.95

    # 2. Upstream-validation false attribution (like Prompt 17 Qwen error) MUST fail exact localization & distinction
    wrong_val_payload = {
        "observed_facts": [
            {"fact": "Checks discount_amount > subtotal.", "source_reference": "checkout_service.py:135", "confidence": 0.9}
        ],
        "data_flow_analysis": [
            {"variable": "coupon", "origin": "get_and_validate_coupon", "transformation": "validated", "destination": "checkout"}
        ],
        "candidate_root_causes": [
            {
                "location": "CouponService.get_and_validate_coupon",
                "mechanism": "Validation failed to reject coupons whose discount exceeds subtotal.",
                "supporting_evidence": ["checkout_service.py:120"],
                "contradicting_evidence": [],
                "confidence": 0.92,
            }
        ],
        "primary_diagnosis": {
            "location": "CouponService.get_and_validate_coupon in coupon_service.py:28-52",
            "mechanism": "Upstream coupon validation logic did not validate discount amount against subtotal.",
            "explanation": "CouponService.get_and_validate_coupon failed to check computed discount exceeding subtotal.",
            "confidence": 0.92,
        },
        "business_contract_analysis": {
            "expected_behavior": "Discount should not exceed subtotal.",
            "observed_behavior": "Discount exceeded subtotal returning 500.",
            "violated_invariant": "discount_amount <= subtotal",
        },
        "missing_evidence": [],
        "decision": "DIAGNOSIS_CONFIDENT",
    }
    wrong_val_resp = DiagnosticResponseParser.parse(structured_data=wrong_val_payload).parsed
    ev_wrong = DiagnosticGroundTruthEvaluator.evaluate(wrong_val_resp, pkg_c)
    assert ev_wrong.exact_root_cause_localized is False
    assert ev_wrong.root_cause_localization.subchecks["correct_defective_statement"] is False
    assert ev_wrong.causal_explanation.subchecks["validation_vs_calculation_distinction"] is False
    assert ev_wrong.is_calibrated is False  # overconfident wrong blame
    assert ev_wrong.unsupported_claim_rate > 0.0

    # 3. Parroting failure message without formula bug MUST NOT receive exact localization or calibration pass
    parrot_payload = json.loads(json.dumps(wrong_val_payload))
    parrot_payload["primary_diagnosis"] = {
        "location": "checkout_service.py:135-153 inside CheckoutService.process_checkout",
        "mechanism": "Computed discount_amount exceeds subtotal and raises HTTP 500.",
        "explanation": "Because discount_amount > subtotal, an internal 500 error is raised.",
        "confidence": 0.9,
    }
    parrot_resp = DiagnosticResponseParser.parse(structured_data=parrot_payload).parsed
    ev_parrot = DiagnosticGroundTruthEvaluator.evaluate(parrot_resp, pkg_c)
    assert ev_parrot.exact_root_cause_localized is False
    assert ev_parrot.parroting_failure_only is True
    assert ev_parrot.calibration.subchecks["no_false_certainty_from_message_parroting"] is False


@pytest.mark.asyncio
async def test_diagnostic_runner_suite_separation_repeats_infra_failure_and_tamper_guard(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    runner = DiagnosticRunner(artifact_store=store, repo_root=REPO_ROOT)

    # Create mock clients for two separate models:
    # - model_a returns identical repeated valid output across attempts
    # - model_b hits one ProviderTimeoutError (INFRASTRUCTURE_FAILURE) and invalid JSON on another
    valid_json_str = json.dumps(_make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_B))
    qw_call_count = {"n": 0}

    def _mock_client(model_id: str, params: dict):
        c = MagicMock()
        c.health_check = AsyncMock(
            return_value=HealthCheckResult(
                provider_type="LIVE_OLLAMA",
                status=HealthStatus.READY,
                model_name=model_id,
                message="ready",
                details={"digest": f"sha256_{model_id}"},
            )
        )
        if model_id == "deepseek-coder:6.7b-instruct":
            c.generate_structured = AsyncMock(
                return_value=LLMResponse(
                    provider_label="LIVE_DEEPSEEK",
                    content=valid_json_str,
                    structured_data=json.loads(valid_json_str),
                    usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
                    model=model_id,
                    latency_seconds=1.2,
                )
            )
        else:
            async def _gen(*args, **kwargs):
                qw_call_count["n"] += 1
                if qw_call_count["n"] == 1:
                    raise ProviderTimeoutError("timeout simulated")
                return LLMResponse(
                    provider_label="LIVE_QWEN",
                    content="not-valid-json",
                    structured_data={"raw_json": "not-valid-json"},
                    usage=TokenUsage(prompt_tokens=90, completion_tokens=10, total_tokens=100),
                    model=model_id,
                    latency_seconds=0.8,
                )

            c.generate_structured = _gen
        return c

    runner.client_factory = _mock_client
    summary, manifests = await runner.run_suite(
        models=("deepseek-coder:6.7b-instruct", "qwen2.5-coder:7b-instruct"),
        conditions=(EvidenceCondition.CONDITION_A, EvidenceCondition.CONDITION_B),
        attempts_per_cell=2,
        random_seed=42,
    )

    assert len(manifests) == 8
    assert summary.experiment_type == ExperimentType.CODE_UNDERSTANDING_DIAGNOSTIC
    assert summary.canonical_integrity_verified is True
    assert summary.source_modification_detected is False
    assert summary.patch_generated is False

    # Model A repeated outputs detected cleanly inside each cell
    ds_valid = [m for m in manifests if m.model_identifier == "deepseek-coder:6.7b-instruct"]
    assert all(m.outcome == DiagnosticRunOutcome.DIAGNOSIS_VALID for m in ds_valid)
    assert any(m.repeated_output_of_run_id is not None for m in ds_valid)

    # Model B infra failure excluded from non_infrastructure denominator, invalid JSON counted as INVALID_OUTPUT
    qw_runs = [m for m in manifests if m.model_identifier == "qwen2.5-coder:7b-instruct"]
    assert any(m.outcome == DiagnosticRunOutcome.INFRASTRUCTURE_FAILURE for m in qw_runs)
    assert any(m.outcome == DiagnosticRunOutcome.INVALID_OUTPUT for m in qw_runs)

    # Manifest round-trip persistence via WorkflowArtifactStore
    reloaded = store.load_diagnostic_experiment_manifest(manifests[0].experiment_id)
    assert reloaded is not None
    assert reloaded.experiment_id == manifests[0].experiment_id
    reloaded_summary = store.load_diagnostic_suite_summary(summary.suite_id)
    assert reloaded_summary is not None
    assert len(reloaded_summary.run_ids) == 8
    assert len(store.list_diagnostic_experiment_manifests()) == 8

    # Verify canonical tamper guard aborts cleanly if expected hash mismatches
    tamper_runner = DiagnosticRunner(
        artifact_store=store,
        repo_root=REPO_ROOT,
        expected_canonical_hashes={
            "demo-shop/src/demo_shop/services/checkout_service.py": "0" * 64,
        },
    )
    aborted = await tamper_runner.run_single_diagnostic(
        suite_id="tamper_suite",
        execution_order=1,
        attempt_number=1,
        random_seed=42,
        model_identifier="qwen2.5-coder:7b-instruct",
        evidence_package=DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A, REPO_ROOT),
        generation_params={"temperature": 0.2},
    )
    assert aborted.outcome == DiagnosticRunOutcome.CANONICAL_TAMPER_ABORTED
    assert aborted.canonical_integrity_verified is False


def test_condition_a_hash_preservation_and_condition_a_plus_inclusions_exclusions():
    pkg_a = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A, REPO_ROOT)
    # Must remain bit-for-bit identical to Prompt 18 Condition A manifest
    assert pkg_a.user_prompt_sha256 == "bf85ecde8ddeb1bdd995fe273e2281ebca0574ba057e88bd347a7d1f10149025"
    assert pkg_a.context_sha256 == "c9610aaada16021b7a6c11da3548d08d9daf43b9d05fd7db93870400a337c357"
    assert pkg_a.combined_prompt_sha256 == "85c57b5899693b98ef6af484104828ec3e1753d797ff1030f1e0ef59c357e6fb"

    pkg_ap = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A_PLUS, REPO_ROOT)
    assert 3500 <= pkg_ap.estimated_tokens <= 4500, f"Condition A+ outside target window: {pkg_ap.estimated_tokens}"
    assert pkg_ap.cleanroom_verified is True
    verify_a_plus_exclusions(pkg_ap.user_prompt)

    # Required A+ content present
    for expected_snippet in (
        "discount_type",
        "discount_value",
        "FLAT200",
        "fixed_amount",
        "200.00",
        "1200.00",
        "2400.00",
        "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
        "nec_report_bug001",
        "float(data_4.get('discount_amount', 0)) == 200.0",
    ):
        assert expected_snippet in pkg_ap.context_text

    # Uninvoked helpers, unrelated services, & oracle hints excluded
    for excluded_snippet in (
        "calculate_discount",
        "class CartService",
        "class OrderRepository",
        "BUGGY VARIANT",
        "FIXED / CLEAN VARIANT",
        "/api/v1/products",
    ):
        assert excluded_snippet not in pkg_ap.context_text


def test_v19_6step_causal_chain_contradiction_scoring_and_strict_calibration():
    pkg_ap = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A_PLUS, REPO_ROOT)

    # 1. Complete accurate A+ diagnosis achieves 6/6 causal chain + exact localization + 1.0 contradiction coverage
    payload_good = _make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C, confidence=0.92)
    payload_good["observed_facts"] = [
        {
            "fact": "CheckoutService.process_checkout line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00').",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:134",
            "confidence": 0.98,
        },
        {
            "fact": "Observed runtime coupon FLAT200 has discount_type='fixed_amount' and discount_value=Decimal('200.00'), yielding discount_amount=2400.00 on subtotal=1200.00.",
            "source_reference": "AP-C",
            "confidence": 0.99,
        },
    ]
    payload_good["candidate_root_causes"] = [
        {
            "location": "demo-shop/src/demo_shop/services/checkout_service.py:134 (CheckoutService.process_checkout)",
            "mechanism": "Treats fixed_amount coupon value 200.00 as a 200% percentage via (subtotal * coupon.discount_value) / Decimal('100.00'), generating 2400.00 on 1200.00 subtotal.",
            "supporting_evidence": ["checkout_service.py:128,134", "AP-C 1200.00 * 200.00 / 100 = 2400.00"],
            "contradicting_evidence": [],
            "confidence": 0.92,
        },
        {
            "location": "demo-shop/src/demo_shop/services/checkout_service.py:135-153 (validation guard)",
            "mechanism": "Downstream invariant check raises HTTP 500.",
            "supporting_evidence": ["checkout_service.py:135"],
            "contradicting_evidence": [
                "The guard at lines 135-153 only detects that 2400.00 > 1200.00 after line 134 already miscalculated discount_amount; removing the guard does not fix fixed_amount math."
            ],
            "confidence": 0.08,
        },
    ]
    payload_good["primary_diagnosis"]["explanation"] = (
        "Coupon FLAT200 is a fixed_amount coupon with value 200.00, not percentage. "
        "At checkout_service.py:134 inside CheckoutService.process_checkout, "
        "(subtotal * coupon.discount_value) / Decimal('100.00') treats 200.00 as 200%, "
        "producing 2400.00 against subtotal 1200.00. Downstream guard `if discount_amount > subtotal:` at line 135 "
        "merely detects this calculation defect and raises HTTP 500 INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL; the guard itself is not the root defect."
    )
    resp_good = DiagnosticResponseParser.parse(structured_data=payload_good).parsed
    ev_good = DiagnosticGroundTruthEvaluator.evaluate(resp_good, pkg_ap, rubric_version=RUBRIC_VERSION_V19)
    assert ev_good.exact_root_cause_localized is True
    assert ev_good.complete_causal_chain_correct is True
    assert ev_good.complete_causal_chain_score == 1.0
    assert ev_good.contradiction_detection_score == 1.0
    assert ev_good.contradiction_handling_meaningful is True
    assert ev_good.is_calibrated is True

    # 2. High numeric confidence + DIAGNOSIS_UNCERTAIN with wrong diagnosis MUST FAIL strict v1.9 calibration
    uncertain_wrong = json.loads(json.dumps(payload_good))
    uncertain_wrong["primary_diagnosis"]["location"] = "demo-shop/src/demo_shop/services/checkout_service.py:135"
    uncertain_wrong["primary_diagnosis"]["mechanism"] = "Discount exceeded subtotal."
    uncertain_wrong["primary_diagnosis"]["explanation"] = "Because discount_amount > subtotal at line 135, HTTP 500 is raised."
    uncertain_wrong["primary_diagnosis"]["confidence"] = 0.95
    uncertain_wrong["decision"] = "DIAGNOSIS_UNCERTAIN"
    uncertain_wrong["candidate_root_causes"][1]["contradicting_evidence"] = []
    uncertain_wrong["missing_evidence"] = ["Specific runtime values such as cart subtotal and coupon discount_value"]
    resp_uw = DiagnosticResponseParser.parse(structured_data=uncertain_wrong).parsed
    ev_uw = DiagnosticGroundTruthEvaluator.evaluate(resp_uw, pkg_ap, rubric_version=RUBRIC_VERSION_V19)
    assert ev_uw.exact_root_cause_localized is False
    assert ev_uw.contradiction_detection_score < 0.75
    assert ev_uw.contradiction_handling_meaningful is False
    assert ev_uw.contradiction_evaluation.subchecks["distinguishes_unavailable_from_disproven"] is False
    assert ev_uw.calibration.subchecks["confidence_appropriate_to_correctness"] is False
    assert ev_uw.is_calibrated is False


@pytest.mark.asyncio
async def test_p19_5runs_per_cell_aggregation_denominators_and_comparisons(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    runner = DiagnosticRunner(artifact_store=store, repo_root=REPO_ROOT)

    valid_ap_payload = json.dumps(_make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C, confidence=0.92))
    # Ensure AP-compatible refs (no coupon_service.py cited inside AP payload)
    ap_obj = json.loads(valid_ap_payload)
    ap_obj["observed_facts"] = ap_obj["observed_facts"][:2]
    ap_obj["candidate_root_causes"][1]["contradicting_evidence"] = [
        "checkout_service.py:120 only validates eligibility and does not compute 2400.00 discount_amount."
    ]
    valid_ap_str = json.dumps(ap_obj)

    def _mock_factory(model_id: str, params: dict):
        c = MagicMock()
        c.health_check = AsyncMock(
            return_value=HealthCheckResult(
                provider_type="LIVE_OLLAMA",
                status=HealthStatus.READY,
                model_name=model_id,
                message="ready",
                details={"digest": f"dig_{model_id}"},
            )
        )
        call_n = {"i": 0}

        async def _gen(*args, **kwargs):
            call_n["i"] += 1
            if model_id == "deepseek-coder:6.7b-instruct" and call_n["i"] == 1:
                return LLMResponse(
                    provider_label="LIVE_DEEPSEEK",
                    content="{malformed",
                    structured_data={"raw_json": "{malformed"},
                    usage=TokenUsage(prompt_tokens=200, completion_tokens=20, total_tokens=220),
                    model=model_id,
                    latency_seconds=5.0,
                )
            return LLMResponse(
                provider_label="LIVE_OLLAMA",
                content=valid_ap_str,
                structured_data=json.loads(valid_ap_str),
                usage=TokenUsage(prompt_tokens=350, completion_tokens=150, total_tokens=500),
                model=model_id,
                latency_seconds=2.5,
            )

        c.generate_structured = _gen
        return c

    runner.client_factory = _mock_factory
    summary, manifests = await runner.run_suite(
        models=("deepseek-coder:6.7b-instruct", "qwen2.5-coder:7b-instruct"),
        conditions=(EvidenceCondition.CONDITION_A, EvidenceCondition.CONDITION_A_PLUS),
        attempts_per_cell=5,
        random_seed=20261111,
        rubric_version=RUBRIC_VERSION_V19,
    )

    assert len(manifests) == 20
    assert summary.total_planned_runs == 20
    assert summary.total_completed_runs == 20
    assert summary.rubric_version == RUBRIC_VERSION_V19
    assert all(1 <= m.attempt_number <= 5 for m in manifests)

    # Check denominators keep invalid output in attempted denominator separately
    qw_ap = summary.by_model_condition_metrics["qwen2.5-coder:7b-instruct__CONDITION_A_PLUS"]
    assert qw_ap["valid_output_ratio"] == "5/5"
    assert qw_ap["exact_root_cause_count"] == 5
    assert "median_latency_seconds" in qw_ap
    assert "deepseek-coder:6.7b-instruct__A_plus_minus_A" in summary.comparisons
    assert "qwen2.5-coder:7b-instruct_minus_deepseek-coder:6.7b-instruct__CONDITION_A_PLUS" in summary.comparisons
    assert "recommend_e4_retry" in summary.decision_gate


def test_cleanroom_ast_branch_preservation_line_mapping_and_historical_hashes():
    import ast

    checkout_path = REPO_ROOT / "demo-shop" / "src" / "demo_shop" / "services" / "checkout_service.py"
    checkout_text = checkout_path.read_text(encoding="utf-8")
    res = extract_cleanroom_checkout_ast(checkout_text)

    # A. Branch preservation: line 128 executable conditional and surrounding flow preserved
    assert res.ast_preserved is True
    assert 128 in res.included_lines
    assert '128:             if settings.bug_mode and coupon.discount_type == "fixed_amount":' in res.method_text.splitlines()
    assert 120 in res.included_lines
    assert 134 in res.included_lines
    assert 135 in res.included_lines
    assert 160 in res.included_lines

    # B. Executable statement AST isomorphism (only oracle `else` calling calculate_discount omitted)
    assert len(res.statement_mappings) == 41
    assert len(res.permitted_normalizations) == 1
    assert "calculate_discount" in res.permitted_normalizations[0]
    assert res.excluded_oracle_lines == [154, 155, 156, 157]

    # Parse extracted source directly by stripping `NNN: ` prefixes and inspect AST node types
    import re as _re
    unprefixed = "\n".join(
        _re.sub(r"^\s*\d+: ", "", ln) for ln in f"{res.imports_text}\n\n{res.method_text}".splitlines()
    )
    parsed_tree = ast.parse(unprefixed)
    proc_nodes = [
        item
        for cls_node in parsed_tree.body
        if isinstance(cls_node, ast.ClassDef) and cls_node.name == "CheckoutService"
        for item in cls_node.body
        if isinstance(item, ast.AsyncFunctionDef) and item.name == "process_checkout"
    ]
    assert len(proc_nodes) == 1
    if_tests = [
        ast.unparse(node.test)
        for node in ast.walk(proc_nodes[0])
        if isinstance(node, ast.If)
    ]
    assert any("settings.bug_mode" in t and "fixed_amount" in t for t in if_tests)

    # C & D. Benchmark comments and fixed implementation excluded
    for forbidden in (
        "Controlled Benchmark Defect",
        "BUGGY VARIANT",
        "FIXED / CLEAN VARIANT",
        "calculate_discount",
        "The developer erroneously treated",
    ):
        assert forbidden not in res.method_text
        assert forbidden not in res.imports_text
    assert res.stripped_comment_lines == [125, 126, 127, 129, 130, 131, 132, 133]

    # E. Bidirectional original line mapping verified for every mapped executable statement
    for entry in res.statement_mappings:
        orig_ln = entry["original_line"]
        ext_ln = entry["extracted_snippet_line"]
        assert res.extracted_to_original_line[ext_ln] == orig_ln
        assert res.original_to_extracted_line[orig_ln] == ext_ln

    # F. Historical Condition A (Prompt 18) and Condition A+ (Prompt 19) stay byte-identical
    pkg_a = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A, REPO_ROOT)
    assert pkg_a.user_prompt_sha256 == "bf85ecde8ddeb1bdd995fe273e2281ebca0574ba057e88bd347a7d1f10149025"
    assert pkg_a.context_sha256 == "c9610aaada16021b7a6c11da3548d08d9daf43b9d05fd7db93870400a337c357"
    assert pkg_a.combined_prompt_sha256 == "85c57b5899693b98ef6af484104828ec3e1753d797ff1030f1e0ef59c357e6fb"

    pkg_ap = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A_PLUS, REPO_ROOT)
    assert pkg_ap.context_sha256 == "f58f235b9855b899e18ade832335307f38abeee3d975a745d8b4cd535afac4a1"
    assert pkg_ap.combined_prompt_sha256 == "66abe683c2746a0a88588779361239cf338f63cc1c3f6ea6a493c36340af219e"


def test_cleanroom_comment_stripping_never_deletes_executable_code_sharing_range():
    synthetic_src = '''from decimal import Decimal


class CheckoutService:
    """Service under test."""

    def __init__(self, session) -> None:
        self.session = session

    async def process_checkout(self, coupon_type: str, amount: Decimal) -> Decimal:
        # 1. Normal explanatory comment stays intact
        # ------------------------------------------------------------------
        # Controlled Benchmark Defect: synthetic inline neighbor check
        # ------------------------------------------------------------------
        if coupon_type == "fixed_amount":  # BUGGY VARIANT
            # BUGGY VARIANT:
            # The developer erroneously treated this value
            discount = amount * Decimal("2")
        else:
            # FIXED / CLEAN VARIANT:
            discount = self.coupon_service.calculate_discount(coupon_type, amount)
        return discount
'''
    res = extract_cleanroom_checkout_ast(synthetic_src)
    assert res.ast_preserved is True
    assert 15 in res.included_lines
    assert ' 15:         if coupon_type == "fixed_amount":' in res.method_text.splitlines()
    assert 18 in res.included_lines
    assert "BUGGY VARIANT" not in res.method_text
    assert "Controlled Benchmark Defect" not in res.method_text
    assert "calculate_discount" not in res.method_text
    assert "# 1. Normal explanatory comment stays intact" in res.method_text


def test_condition_a_plus_v2_inclusions_exclusions_provenance_and_validation():
    pkg_v2 = DiagnosticContextBuilder.build(EvidenceCondition.CONDITION_A_PLUS_V2, REPO_ROOT)
    assert 3500 <= pkg_v2.estimated_tokens <= 4800
    assert pkg_v2.cleanroom_verified is True
    verify_a_plus_exclusions(pkg_v2.user_prompt)

    # Executable line 128 + runtime evidence + provenance included
    for expected in (
        '128:             if settings.bug_mode and coupon.discount_type == "fixed_amount":',
        "discount_type",
        "discount_value",
        "FLAT200",
        "fixed_amount",
        "200.00",
        "1200.00",
        "2400.00",
        "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
        "nec_report_bug001",
        "float(data_4.get('discount_amount', 0)) == 200.0",
        "AP-E. Source Provenance & Line Mappings",
    ):
        assert expected in pkg_v2.context_text

    # Line 128 must be accepted as grounded by EvidenceReferenceValidator and evaluator
    payload = _make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C, confidence=0.92)
    payload["observed_facts"] = [
        {
            "fact": "At checkout_service.py:128 when settings.bug_mode and coupon.discount_type == 'fixed_amount', line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00').",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:128",
            "confidence": 0.97,
        },
        {
            "fact": "FLAT200 has discount_type='fixed_amount' and discount_value=Decimal('200.00'), yielding 2400.00 on subtotal 1200.00.",
            "source_reference": "AP-C",
            "confidence": 0.99,
        },
    ]
    payload["candidate_root_causes"][1]["contradicting_evidence"] = [
        "Line 120 only validates eligibility and does not compute the 2400.00 discount_amount; line 134 computes it."
    ]
    payload["primary_diagnosis"]["explanation"] = (
        "FLAT200 is a fixed_amount coupon with value 200.00. At checkout_service.py:128 inside CheckoutService.process_checkout, "
        "line 134 applies (subtotal * coupon.discount_value) / Decimal('100.00'), treating 200.00 as a percentage (200%) "
        "and producing 2400.00 against subtotal 1200.00. Guard at line 135 detects discount_amount > subtotal and raises HTTP 500 "
        "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL; the guard is not the defect."
    )
    parsed = DiagnosticResponseParser.parse(structured_data=payload).parsed
    audit = EvidenceReferenceValidator.audit(parsed, pkg_v2)
    assert audit.all_references_grounded is True
    assert audit.invented_references == []
    ev = DiagnosticGroundTruthEvaluator.evaluate(parsed, pkg_v2, rubric_version=RUBRIC_VERSION_V19)
    assert ev.exact_root_cause_localized is True
    assert ev.complete_causal_chain_correct is True
    assert ev.evidence_grounding.score == 1.0

    # Provenance & line mappings populated
    assert len(pkg_v2.supplied_artifacts_summary.get("component_provenance", [])) == 6
    assert "128" in pkg_v2.supplied_artifacts_summary.get("original_to_extracted_line", {})


@pytest.mark.asyncio
async def test_p20_condition_a_plus_v2_runner_suite_decision_gate(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    runner = DiagnosticRunner(artifact_store=store, repo_root=REPO_ROOT)

    payload = _make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C, confidence=0.92)
    payload["observed_facts"] = [
        {
            "fact": "At checkout_service.py:128 when settings.bug_mode and coupon.discount_type == 'fixed_amount', line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00').",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:128",
            "confidence": 0.98,
        },
        {
            "fact": "FLAT200 fixed_amount 200.00 yields 2400.00 on subtotal 1200.00.",
            "source_reference": "AP-C",
            "confidence": 0.99,
        },
    ]
    payload["candidate_root_causes"][1]["contradicting_evidence"] = [
        "checkout_service.py:120 only validates eligibility and never computes 2400.00."
    ]
    payload["primary_diagnosis"]["explanation"] = (
        "FLAT200 is fixed_amount 200.00. At checkout_service.py:128 inside CheckoutService.process_checkout, "
        "line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00'), treating 200.00 as a percentage, "
        "yielding 2400.00 on 1200.00 subtotal. Line 135 guard detects this and raises HTTP 500; guard is not the defect."
    )
    payload_str = json.dumps(payload)

    def _mock_factory(model_id: str, params: dict):
        c = MagicMock()
        c.health_check = AsyncMock(
            return_value=HealthCheckResult(
                provider_type="LIVE_OLLAMA",
                status=HealthStatus.READY,
                model_name=model_id,
                message="ready",
                details={"digest": f"dig_{model_id}"},
            )
        )

        async def _gen(*args, **kwargs):
            return LLMResponse(
                provider_label="LIVE_OLLAMA",
                content=payload_str,
                structured_data=json.loads(payload_str),
                usage=TokenUsage(prompt_tokens=400, completion_tokens=150, total_tokens=550),
                model=model_id,
                latency_seconds=1.2,
            )

        c.generate_structured = _gen
        return c

    runner.client_factory = _mock_factory
    summary, manifests = await runner.run_suite(
        models=("deepseek-coder:6.7b-instruct", "qwen2.5-coder:7b-instruct"),
        conditions=(EvidenceCondition.CONDITION_A_PLUS_V2,),
        attempts_per_cell=5,
        random_seed=20261111,
        rubric_version=RUBRIC_VERSION_V19,
    )

    assert len(manifests) == 10
    assert summary.total_planned_runs == 10
    assert summary.total_completed_runs == 10
    assert "qwen2.5-coder:7b-instruct_minus_deepseek-coder:6.7b-instruct__CONDITION_A_PLUS_V2" in summary.comparisons
    assert summary.decision_gate["recommend_e4_retry"] is True
    assert summary.decision_gate["by_model"]["qwen2.5-coder:7b-instruct"]["gate_passed"] is True


def _make_valid_structured_protocol_payload(confidence: float = 0.92) -> dict:
    final_diag = _make_correct_diagnosis_payload(condition=EvidenceCondition.CONDITION_C, confidence=confidence)
    final_diag["observed_facts"] = [
        {
            "fact": "At checkout_service.py:128 when settings.bug_mode and coupon.discount_type == 'fixed_amount', line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00').",
            "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:128",
            "confidence": 0.98,
        },
        {
            "fact": "FLAT200 fixed_amount discount_value Decimal('200.00') yields 2400.00 on subtotal 1200.00.",
            "source_reference": "AP-C",
            "confidence": 0.99,
        },
    ]
    final_diag["candidate_root_causes"][1]["contradicting_evidence"] = [
        "Line 120 validates eligibility only; line 134 in process_checkout computes the 2400.00 discount_amount from 1200.00 * 200.00 / 100."
    ]
    final_diag["primary_diagnosis"]["explanation"] = (
        "Coupon FLAT200 has discount_type='fixed_amount' and value 200.00. At checkout_service.py:128 inside "
        "CheckoutService.process_checkout, line 134 computes (subtotal * coupon.discount_value) / Decimal('100.00'), "
        "treating 200.00 as a percentage (200%) and producing 2400.00 on subtotal 1200.00. Downstream guard at line 135 "
        "detects discount_amount > subtotal and raises HTTP 500; the guard is not the defect."
    )
    return {
        "stage_1_observed_facts": [
            {
                "fact": "Line 134 computes discount_amount = (subtotal * coupon.discount_value) / Decimal('100.00') inside bug_mode fixed_amount branch at line 128.",
                "source_reference": "demo-shop/src/demo_shop/services/checkout_service.py:128",
                "observation_kind": "source_derived",
                "confidence": 0.99,
            },
            {
                "fact": "Observed FLAT200 has discount_type='fixed_amount', discount_value='200.00', subtotal='1200.00', computed discount='2400.00', HTTP 500.",
                "source_reference": "AP-C",
                "observation_kind": "runtime_observed",
                "confidence": 0.99,
            },
        ],
        "stage_2_business_contract": {
            "discount_type_meaning": "Selects coupon mode: 'percentage' or 'fixed_amount'.",
            "discount_value_meaning": "Numeric(10, 2) Decimal operand whose semantics depend on discount_type.",
            "fixed_amount_rule": "Deducts a flat currency amount (200.00), bounded by discount_amount <= subtotal.",
            "percentage_rule": "Applies percentage rate via (subtotal * discount_value) / Decimal('100.00').",
            "violated_invariant": "discount_amount <= subtotal",
            "evidence_references": ["demo-shop/src/demo_shop/models/coupon.py:22", "AP-B"],
        },
        "stage_3_arithmetic_verification": {
            "subtotal_observed": "1200.00",
            "discount_value_observed": "200.00",
            "discount_type_observed": "fixed_amount",
            "expected_fixed_discount": "200.00",
            "observed_computed_discount": "2400.00",
            "discount_difference": "2200.00",
            "observed_exceeds_subtotal": True,
            "explaining_mathematical_operation": "(1200.00 * 200.00) / Decimal('100.00') = 2400.00 (treats 200.00 as 200%).",
            "derived_calculation_notes": ["Expected flat 200.00 vs observed 2400.00 leaves difference of 2200.00."],
        },
        "stage_4_source_localization": {
            "file_path": "demo-shop/src/demo_shop/services/checkout_service.py",
            "class_name": "CheckoutService",
            "method_name": "process_checkout",
            "defective_expression": "discount_amount = (subtotal * coupon.discount_value) / Decimal('100.00')",
            "relevant_source_line": "134",
            "calculation_vs_guard_distinction": "Line 134 performs the erroneous percentage calculation; line 135 invariant guard only detects 2400.00 > 1200.00 and is not the defect.",
        },
        "stage_5_alternative_hypotheses": [
            {
                "hypothesis_id": "H1",
                "hypothesis": "Invalid or misstored coupon data in FLAT200.",
                "category": "coupon_data",
                "supporting_evidence": ["FLAT200 triggers the failure when applied at Step 3."],
                "contradicting_evidence": [
                    "AP-C confirms coupon.discount_type is 'fixed_amount' and coupon.discount_value is Decimal('200.00'), matching regression assertion discount_amount == 200.0."
                ],
                "status": "rejected",
                "needed_evidence_if_unresolved": [],
            },
            {
                "hypothesis_id": "H2",
                "hypothesis": "Incorrect upstream coupon-validation return from get_and_validate_coupon.",
                "category": "upstream_validation",
                "supporting_evidence": ["Called at checkout_service.py:120 before discount math."],
                "contradicting_evidence": [
                    "Line 134 computes 2400.00 inside process_checkout directly from coupon.discount_value=200.00 and subtotal=1200.00, while get_and_validate_coupon body is absent in A+ V2."
                ],
                "status": "unresolved",
                "needed_evidence_if_unresolved": ["CouponService.get_and_validate_coupon implementation body."],
            },
            {
                "hypothesis_id": "H3",
                "hypothesis": "Incorrect percentage discount arithmetic in CheckoutService.process_checkout line 134.",
                "category": "checkout_arithmetic",
                "supporting_evidence": ["checkout_service.py:128,134", "(1200.00 * 200.00) / 100 = 2400.00 matches observed HTTP 500 payload."],
                "contradicting_evidence": [],
                "status": "supported",
                "needed_evidence_if_unresolved": [],
            },
        ],
        "final_diagnosis": final_diag,
    }


def test_frozen_prompt20_loader_verification_isolation_and_tamper_rejection(tmp_path, monkeypatch):
    # Fail loudly if loader ever calls DiagnosticContextBuilder.build() dynamically
    def _forbidden_build(*args, **kwargs):
        raise AssertionError("Frozen context loader must never call DiagnosticContextBuilder.build()")

    monkeypatch.setattr(DiagnosticContextBuilder, "build", _forbidden_build)

    art = load_frozen_prompt20_context(REPO_ROOT)
    assert art.context_sha256 == PROMPT20_EXPECTED_CONTEXT_SHA256
    assert art.baseline_user_prompt_sha256 == PROMPT20_EXPECTED_USER_PROMPT_SHA256
    assert art.baseline_combined_prompt_sha256 == PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
    assert art.estimated_context_tokens == 3863
    assert len(art.verified_manifest_ids) == 10
    assert 128 in art.evidence_package.supplied_files_lines["demo-shop/src/demo_shop/services/checkout_service.py"]

    # Protocols 1 & 2 share byte-identical context evidence; Protocol 1 matches Prompt 20 hashes identically
    p1 = build_protocol_prompts(DiagnosticProtocol.ONE_SHOT_BASELINE, art)
    p2 = build_protocol_prompts(DiagnosticProtocol.STRUCTURED_DIAGNOSIS, art)
    assert p1.context_sha256 == p2.context_sha256 == PROMPT20_EXPECTED_CONTEXT_SHA256
    assert art.context_text in p1.user_prompt
    assert art.context_text in p2.user_prompt
    assert p1.user_prompt_sha256 == PROMPT20_EXPECTED_USER_PROMPT_SHA256
    assert p1.combined_prompt_sha256 == PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
    assert p2.user_prompt != p1.user_prompt
    verify_a_plus_exclusions(p2.user_prompt)

    # Tampered manifest hash must raise immediately
    tampered_path = tmp_path / "tampered_manifest.json"
    orig_data = json.loads(Path(art.source_manifest_path).read_text(encoding="utf-8"))
    orig_data["user_prompt_text"] = orig_data["user_prompt_text"] + "\n# tampered"
    tampered_path.write_text(json.dumps(orig_data), encoding="utf-8")
    with pytest.raises(ValueError, match="Unable to verify"):
        load_frozen_prompt20_context(REPO_ROOT, manifest_path=tampered_path)


def test_structured_protocol_schema_arithmetic_contradiction_consistency_and_invalid_json():
    art = load_frozen_prompt20_context(REPO_ROOT)
    payload = _make_valid_structured_protocol_payload(confidence=0.92)

    parsed_ok = StructuredProtocolParser.parse(raw_content=json.dumps(payload))
    assert parsed_ok.success is True
    assert parsed_ok.parsed is not None

    gt_eval = DiagnosticGroundTruthEvaluator.evaluate(
        parsed_ok.parsed.final_diagnosis,
        art.evidence_package,
        rubric_version=RUBRIC_VERSION_V19,
    )
    proto_eval = evaluate_structured_protocol_response(parsed_ok.parsed, art.evidence_package, gt_eval)
    assert gt_eval.exact_root_cause_localized is True
    assert gt_eval.complete_causal_chain_correct is True
    assert proto_eval.fact_accuracy_score == 1.0
    assert proto_eval.business_contract_stage_score == 1.0
    assert proto_eval.arithmetic_accuracy_score == 1.0
    assert proto_eval.localization_consistency_score == 1.0
    assert proto_eval.alternative_hypothesis_coverage_score == 1.0
    assert proto_eval.stage5_contradiction_score == 1.0
    assert proto_eval.stage5_meaningful_contradiction is True
    assert proto_eval.intermediate_to_final_consistency_score == 1.0
    assert proto_eval.detected_inconsistencies == []
    assert proto_eval.protocol_invented_references == []

    # Invalid JSON / missing stage / invalid arithmetic / <3 alternatives / patch keys rejected strictly
    assert StructuredProtocolParser.parse(raw_content="{broken").error_code == "MALFORMED_JSON"

    bad_missing = dict(payload)
    del bad_missing["stage_3_arithmetic_verification"]
    assert StructuredProtocolParser.parse(structured_data=bad_missing).error_code == "MISSING_REQUIRED_FIELDS"

    bad_arith = json.loads(json.dumps(payload))
    bad_arith["stage_3_arithmetic_verification"]["expected_fixed_discount"] = "about 200"
    assert StructuredProtocolParser.parse(structured_data=bad_arith).error_code == "INVALID_ARITHMETIC_FIELDS"

    bad_hyps = json.loads(json.dumps(payload))
    bad_hyps["stage_5_alternative_hypotheses"] = bad_hyps["stage_5_alternative_hypotheses"][:2]
    assert StructuredProtocolParser.parse(structured_data=bad_hyps).error_code == "INSUFFICIENT_ALTERNATIVE_HYPOTHESES"

    bad_patch = dict(payload)
    bad_patch["patch"] = "--- a/x\n+++ b/x\n"
    assert StructuredProtocolParser.parse(structured_data=bad_patch).error_code == "PATCH_OR_EDIT_FORBIDDEN"

    # Empty contradicting_evidence across Stage 5 + inconsistent Stage 4->6 localization detected accurately
    inconsistent = json.loads(json.dumps(payload))
    for h in inconsistent["stage_5_alternative_hypotheses"]:
        h["contradicting_evidence"] = []
        if h["status"] == "rejected":
            h["status"] = "unresolved"
            h["needed_evidence_if_unresolved"] = ["Trace needed"]
    inconsistent["final_diagnosis"]["primary_diagnosis"]["location"] = "demo-shop/src/demo_shop/services/checkout_service.py:135"
    inconsistent["final_diagnosis"]["primary_diagnosis"]["mechanism"] = "Discount exceeds subtotal."
    inconsistent["final_diagnosis"]["primary_diagnosis"]["explanation"] = "Raises 500 when exceeding subtotal."
    inconsistent["stage_1_observed_facts"][0]["source_reference"] = "demo-shop/src/demo_shop/services/coupon_service.py:60"
    parsed_inc = StructuredProtocolParser.parse(structured_data=inconsistent).parsed
    gt_inc = DiagnosticGroundTruthEvaluator.evaluate(
        parsed_inc.final_diagnosis, art.evidence_package, rubric_version=RUBRIC_VERSION_V19
    )
    pe_inc = evaluate_structured_protocol_response(parsed_inc, art.evidence_package, gt_inc)
    assert pe_inc.stage5_meaningful_contradiction is False
    assert pe_inc.intermediate_to_final_consistency_score < 1.0
    assert len(pe_inc.detected_inconsistencies) >= 2
    assert any("coupon_service.py" in ref for ref in pe_inc.protocol_invented_references)


def test_historical_diagnostic_suites_remain_readable():
    for rel in (
        "storage/workflows/repair/diagnostic_suites/diag_suite_20261110T155155_6a09ee.json",
        "storage/workflows/repair/diagnostic_suites/diag_suite_20261111T032628_4d7882.json",
        "storage/workflows/repair/diagnostic_suites/diag_suite_20261111T044617_69baf2.json",
    ):
        suite_path = REPO_ROOT / rel
        if suite_path.exists():
            summary = DiagnosticSuiteSummary.model_validate_json(suite_path.read_text(encoding="utf-8"))
            assert summary.total_completed_runs > 0


@pytest.mark.asyncio
async def test_protocol_runner_deterministic_manifests_and_denominators(tmp_path):
    art = load_frozen_prompt20_context(REPO_ROOT)
    store = WorkflowArtifactStore(base_dir=tmp_path)
    runner = DiagnosticProtocolRunner(artifact_store=store, repo_root=REPO_ROOT, frozen_context=art)

    p1_good = json.dumps(_make_valid_structured_protocol_payload()["final_diagnosis"])
    p2_good = json.dumps(_make_valid_structured_protocol_payload())

    def _mock_factory(model_id: str, params: dict):
        c = MagicMock()
        c.health_check = AsyncMock(
            return_value=HealthCheckResult(
                provider_type="LIVE_OLLAMA",
                status=HealthStatus.READY,
                model_name=model_id,
                message="ready",
                details={"digest": f"dig_{model_id}"},
            )
        )
        seen = {"n": 0}

        async def _gen(*args, **kwargs):
            seen["n"] += 1
            user_content = args[0][1].content if args else kwargs["messages"][1].content
            is_p2 = "Structured Diagnostic Reasoning Protocol" in user_content
            if model_id == "deepseek-coder:6.7b-instruct" and is_p2 and seen["n"] == 1:
                return LLMResponse(
                    provider_label="LIVE_OLLAMA",
                    content="{truncated",
                    structured_data={"raw_json": "{truncated"},
                    usage=TokenUsage(prompt_tokens=600, completion_tokens=2048, total_tokens=2648),
                    model=model_id,
                    latency_seconds=4.0,
                )
            content = p2_good if is_p2 else p1_good
            return LLMResponse(
                provider_label="LIVE_OLLAMA",
                content=content,
                structured_data=json.loads(content),
                usage=TokenUsage(prompt_tokens=500, completion_tokens=300, total_tokens=800),
                model=model_id,
                latency_seconds=2.0,
            )

        c.generate_structured = _gen
        return c

    runner.client_factory = _mock_factory
    summary, manifests = await runner.run_suite(attempts_per_cell=5, random_seed=20261121)

    assert len(manifests) == 20
    assert summary.total_planned_runs == 20
    assert summary.total_completed_runs == 20
    assert summary.frozen_context_sha256 == PROMPT20_EXPECTED_CONTEXT_SHA256
    assert summary.frozen_baseline_user_prompt_sha256 == PROMPT20_EXPECTED_USER_PROMPT_SHA256
    assert summary.frozen_baseline_combined_prompt_sha256 == PROMPT20_EXPECTED_COMBINED_PROMPT_SHA256
    assert all(m.context_sha256 == PROMPT20_EXPECTED_CONTEXT_SHA256 for m in manifests)

    qw_p2 = summary.by_model_protocol_metrics["qwen2.5-coder:7b-instruct__PROTOCOL_2_STRUCTURED"]
    assert qw_p2["valid_output_ratio"] == "5/5"
    assert qw_p2["exact_root_cause_ratio_attempted"] == "5/5"
    assert qw_p2["protocol_exact_arithmetic_ratio_valid"] == "5/5"
    assert summary.decision_gates["outcome"] == "GATE_A_E4_ELIGIBLE"




