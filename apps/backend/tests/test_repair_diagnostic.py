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
    DiagnosticResponseParser,
    DiagnosticRunOutcome,
    DiagnosticRunner,
    EvidenceCondition,
    EvidenceReferenceValidator,
    RUBRIC_VERSION_V19,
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

