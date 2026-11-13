"""Prompt 25 deterministic regression suite for generic Layer A, Layer B oracle, symmetry, N/A denominators, and v2.2 runner."""

import ast
import copy
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from apps.backend.tests.test_diagnostic_evaluator_v2 import _eval_v2, _make_v22_gold_payload
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diagnostic import (
    BENCHMARK_ID_BUG001,
    CONTRACT_VERSION_V22,
    DiagnosticContractV22Parser,
    DiagnosticEvaluatorV2,
    DiagnosticRunOutcome,
    DiagnosticV22Runner,
    EVALUATION_LAYER_A,
    EVALUATION_SCOPE_BENCHMARK_ONLY,
    EvidenceCondition,
    EvidencePackage,
    GenericContractEvaluator,
    aggregate_boolean_metric_with_na,
    evaluate_historical_manifest_posthoc,
    load_frozen_prompt20_context,
    verify_evidence_item_provenance,
)
from replaysmith.engine.repair.diagnostic.generic_evaluator import GENERIC_VALIDATOR_VERSION
from replaysmith.engine.repair.diagnostic.protocol_v22 import V22_STRUCTURED_SYSTEM_PROMPT
from replaysmith.engine.repair.provider.models import (
    HealthCheckResult,
    HealthStatus,
    LLMResponse,
    TokenUsage,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


class _FakeOfflineLLMClient:
    """Offline deterministic LLM client returning scripted raw JSON strings cleanly."""

    def __init__(self, model_name: str, responses: List[str], *, healthy: bool = True, digest: str = "sha_dummy") -> None:
        self.model_name = model_name
        self.responses = list(responses)
        self.healthy = healthy
        self.digest = digest
        self.calls = 0

    async def health_check(self) -> HealthCheckResult:
        if not self.healthy:
            return HealthCheckResult(
                provider_type="ollama",
                status=HealthStatus.SERVER_UNREACHABLE,
                model_name=self.model_name,
                message="Simulated offline infra error",
                details={"digest": self.digest},
            )
        return HealthCheckResult(
            provider_type="ollama",
            status=HealthStatus.READY,
            model_name=self.model_name,
            message="Mock ready",
            details={"digest": self.digest},
        )

    async def generate_structured(self, messages: Any, temperature: float = 0.2, max_tokens: int = 2048) -> LLMResponse:
        idx = min(self.calls, len(self.responses) - 1)
        self.calls += 1
        raw = self.responses[idx]
        parsed = None
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                parsed = obj
        except Exception:
            parsed = {"raw_json": raw}
        return LLMResponse(
            provider_label="ollama",
            content=raw,
            structured_data=parsed,
            model=self.model_name,
            latency_seconds=0.25,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )


def test_p25_01_p1_capability_omissions_produce_na():
    """Test 1: P1 manifests omitting unrequested Stage 3/4/5/method slots yield N/A and zero false D on sound diagnoses."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)
    p1_sound_manifest = {
        "experiment_id": "synthetic_p1_sound_04",
        "suite_id": "synthetic_p1_suite",
        "model_identifier": "qwen2.5-coder:14b-instruct-q4_K_M",
        "protocol": "PROTOCOL_1_ONE_SHOT",
        "outcome": "DIAGNOSIS_VALID",
        "ground_truth_evaluation": {
            "root_cause_localization": {"subchecks": {"correct_file": True, "correct_symbol": False, "correct_defective_statement": True}},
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
            "confidence_calibration_error": 0.1666,
        },
        "parsed_one_shot": {
            "observed_facts": [
                {"fact": "HTTP 500 raised when FLAT200 discount 2400.00 exceeds 1200.00.", "source_reference": "checkout_service.py:134", "confidence": 1.0}
            ],
            "data_flow_analysis": [
                {"variable": "discount_amount", "origin": "coupon.discount_value=200.00", "transformation": "(subtotal * coupon.discount_value) / Decimal('100.00')", "destination": "checkout_service.py:134"}
            ],
            "candidate_root_causes": [
                {"location": "checkout_service.py:134-151", "mechanism": "Percentage scaling on fixed_amount", "supporting_evidence": ["checkout_service.py:134"], "contradicting_evidence": [], "confidence": 1.0}
            ],
            "primary_diagnosis": {
                "location": "checkout_service.py:134-151",
                "mechanism": "Should be discount_amount = coupon.discount_value instead of (subtotal * coupon.discount_value) / Decimal('100.00').",
                "explanation": "Applying percentage scaling to fixed_amount generates 2400.00 > 1200.00, violating discount_amount <= subtotal and raising HTTP 500.",
                "confidence": 1.0,
            },
            "business_contract_analysis": {
                "expected_behavior": "Apply flat currency discount 200.00 bounded by subtotal.",
                "observed_behavior": "Computed 2400.00 exceeds subtotal and triggers HTTP 500.",
                "violated_invariant": "discount_amount <= subtotal",
            },
            "missing_evidence": [],
            "decision": "DIAGNOSIS_CONFIDENT",
        },
    }

    ev = evaluate_historical_manifest_posthoc(p1_sound_manifest, frozen.evidence_package)
    assert ev.posthoc_v2_scores["arithmetic_correct"] is None
    assert ev.posthoc_v2_scores["contradiction_sound_stage5"] is None
    assert ev.posthoc_v2_scores["multi_supported_without_justification"] is None
    assert ev.posthoc_v2_scores["falsification_sound"] is None
    assert ev.posthoc_v2_scores["stage4_to_stage6_method_consistent"] is None
    assert ev.posthoc_v2_scores["calibration_v2_sound"] is None
    assert "explicit_stage_5_hypotheses" in ev.not_assessable_capabilities
    assert ev.genuine_reasoning_failures == []


def test_p25_02_p2_malformed_json_classified_as_output_failure_not_reasoning():
    """Test 2: Malformed JSON / unparseable P2 outputs are classified cleanly as A (model output failure), never reasoning failure."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)
    bad_p2 = {
        "experiment_id": "synthetic_p2_bad_json",
        "suite_id": "synthetic_suite",
        "model_identifier": "deepseek-coder:6.7b-instruct",
        "protocol": "PROTOCOL_2_STRUCTURED",
        "outcome": "INVALID_OUTPUT",
        "parse_error_code": "MALFORMED_JSON",
    }
    ev = evaluate_historical_manifest_posthoc(bad_p2, frozen.evidence_package)
    assert ev.model_output_failures == ["INVALID_OUTPUT: MALFORMED_JSON"]
    assert ev.genuine_reasoning_failures == []
    assert "all_downstream_semantic_capabilities" in ev.not_assessable_capabilities
    assert ev.capability_attributions["json_schema_validity"] == ["A_MODEL_OUTPUT_FAILURE"]


def test_p25_03_valid_alternative_arithmetic_formats():
    """Test 3: Alternative valid BUG-001 Stage 3 notation and phrased / Decimal('100.00') vs discount_value pass."""
    for expr in (
        "(1,200.00 * 200.00) / 100 = 2,400.00",
        "1200 * 200% = 2400",
        "200 / 100 = 2.0; 1200 * 2.0 = 2400",
        "Decimal('1200.00') * Decimal('2.00') = 2400.00 [200 / 100]",
    ):
        p = _make_v22_gold_payload()
        p["stage_3_arithmetic_verification"]["operation_expression"] = expr
        res = _eval_v2(p)
        assert res.arithmetic.operation_explains_percentage is True, expr
        assert res.arithmetic.all_passed is True, expr

    # Phrased `/ Decimal('100.00') instead of coupon.discount_value` (without literal word 'percentage') passes Step 2 cleanly
    p_phrase = _make_v22_gold_payload()
    p_phrase["final_diagnosis"]["primary_diagnosis"]["mechanism"] = (
        "Incorrect discount calculation when fixed_amount is active: computes (subtotal * coupon.discount_value) / Decimal('100.00') "
        "instead of simply using coupon.discount_value."
    )
    p_phrase["final_diagnosis"]["primary_diagnosis"]["explanation"] = (
        "Dividing subtotal * discount_value by Decimal('100.00') instead of taking direct fixed amount yields 2400.00 > 1200.00, "
        "violating discount_amount <= subtotal and causing HTTP 500."
    )
    res_p = _eval_v2(p_phrase)
    assert res_p.causal_chain.defective_calculation_identified.passed is True
    assert res_p.causal_chain.all_passed is True


def test_p25_04_incorrect_arithmetic_with_familiar_keywords():
    """Test 4: Keyword stuffing or wrong arithmetic operations containing familiar tokens MUST FAIL arithmetic checks."""
    p_salad = _make_v22_gold_payload()
    p_salad["stage_3_arithmetic_verification"]["operation_expression"] = (
        "subtotal 1200 discount_value 200 percent multiply divide 100 yields 2400"
    )
    assert _eval_v2(p_salad).arithmetic.operation_explains_percentage is False

    p_wrong_ratio = _make_v22_gold_payload()
    p_wrong_ratio["stage_3_arithmetic_verification"]["operation_expression"] = "(1200 * 100) / 50 = 2400"
    assert _eval_v2(p_wrong_ratio).arithmetic.operation_explains_percentage is False

    # EV-DEF-03 contradiction wording with intervening word "used"
    p_formula_used = _make_v22_gold_payload()
    p_formula_used["final_diagnosis"]["primary_diagnosis"]["mechanism"] = (
        "The formula used should be (subtotal * coupon.discount_value) instead of dividing by 100."
    )
    res_fu = _eval_v2(p_formula_used)
    assert res_fu.arithmetic.no_internal_arithmetic_contradiction is False
    assert res_fu.arithmetic.all_passed is False
    assert res_fu.causal_chain.numerical_reasoning_correct.passed is False


def test_p25_05_real_workflow_observation_evidence_without_source_line():
    """Test 5: Valid workflow/runtime observation without .py, ap-, line N, or Class.method passes EV-DEF-04 provenance."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)
    obs_ev = (
        "Runtime trace workflow 4e25e5bb-1d4e-4295-8915-ba4aa8d0edda via POST /api/v1/checkout returned HTTP 500 "
        "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL with discount_amount=2400.00 on subtotal=1200.00."
    )
    prov = verify_evidence_item_provenance("final.primary_diagnosis.supporting_evidence[0]", obs_ev, frozen.evidence_package)
    assert prov.grounded is True
    assert prov.provenance_kind == "workflow_or_artifact_observation"
    assert any("workflow_id" in a for a in prov.matched_anchors)

    p = _make_v22_gold_payload()
    p["final_diagnosis"]["primary_diagnosis"]["supporting_evidence"] = [obs_ev]
    res = _eval_v2(p)
    assert res.reference_audit.all_references_grounded is True
    assert res.generic_validation.provenance_audit.all_references_grounded is True


def test_p25_06_unsupported_vague_or_fabricated_evidence_rejected():
    """Test 6: Vague unverifiable claims ('the logic seems correct') and fabricated workflow IDs MUST BE REJECTED."""
    frozen = load_frozen_prompt20_context(REPO_ROOT)
    for bad_ev in (
        "Coupon 'FLAT200' is validated before processing and the logic seems correct.",
        "Runtime trace workflow 11111111-2222-3333-4444-555555555555 returned HTTP 503 TIMEOUT_ERROR.",
        "The system behavior looks proper for most coupons in checkout.",
    ):
        prov = verify_evidence_item_provenance("stage_5[H2].contradicting_evidence[0]", bad_ev, frozen.evidence_package)
        assert prov.grounded is False, bad_ev

    p = _make_v22_gold_payload()
    p["final_diagnosis"]["primary_diagnosis"]["supporting_evidence"] = [
        "The coupon logic seems correct everywhere."
    ]
    res = _eval_v2(p)
    assert res.reference_audit.all_references_grounded is False
    assert res.generic_validation.passes_generic_contract is False
    assert res.causal_chain.defective_calculation_identified.passed is False


def test_p25_07_stage6_deference_to_stage4_rejected():
    """Test 7: EV-DEF-05 rejects direct & indirect Stage 4 deference across PrimaryDiagnosisV22, contradicting_evidence, and additional_evidence_needed."""
    for field_path, val in (
        ("primary_diagnosis.mechanism", "Refer to the earlier stage for the percentage formula."),
        ("contradicting_evidence", ["Same as what was shown in Stage 5 above."]),
        ("additional_evidence_needed", {"H2": ["See the previous stage gap list."]}),
    ):
        p = _make_v22_gold_payload()
        if field_path == "primary_diagnosis.mechanism":
            p["final_diagnosis"]["primary_diagnosis"]["mechanism"] = val
        elif field_path == "contradicting_evidence":
            p["final_diagnosis"]["contradicting_evidence"] = val
        else:
            p["final_diagnosis"]["additional_evidence_needed"] = val
        res = DiagnosticContractV22Parser.parse(structured_data=p)
        assert not res.success, field_path
        assert res.error_code == "STAGE_DEFERENCE_FORBIDDEN", (field_path, res.error_code)


def test_p25_08_multiple_mutually_exclusive_hypotheses_rejected():
    """Test 8: Multiple mutually exclusive hypotheses supported simultaneously MUST FAIL even if listed in compatible_hypothesis_ids with vague text."""
    p = _make_v22_gold_payload()
    p["stage_5_alternative_hypotheses"][0]["status"] = "supported"
    p["stage_5_alternative_hypotheses"][0]["contradicting_evidence"] = []
    p["final_diagnosis"]["rejected_hypothesis_ids"] = []
    p["final_diagnosis"]["rejection_reasons"] = {}
    p["final_diagnosis"]["compatible_hypothesis_ids"] = ["H1"]
    p["final_diagnosis"]["compatibility_rationale"] = "Both fine."  # non-substantive fluff
    res = _eval_v2(p)
    assert res.falsification.no_unjustified_multiple_supported is False
    assert res.falsification.compatible_hypotheses_accepted is False
    assert res.falsification_sound is False


def test_p25_09_compatible_hypotheses_can_both_be_supported():
    """Test 9: Two genuinely compatible co-factor hypotheses (primary arithmetic defect + enabling bug_mode branch) pass."""
    p = _make_v22_gold_payload()
    # Replace H2 unresolved or add H4 compatible configuration factor alongside H3
    p["stage_5_alternative_hypotheses"].append(
        {
            "hypothesis_id": "H4",
            "hypothesis": "settings.bug_mode configuration gate enables the buggy fixed_amount conditional branch.",
            "supporting_evidence": [
                "demo-shop/src/demo_shop/services/checkout_service.py:128 gates line 134 behind settings.bug_mode."
            ],
            "contradicting_evidence": [],
            "missing_evidence": [],
            "status": "supported",
            "confidence": 0.92,
        }
    )
    p["final_diagnosis"]["compatible_hypothesis_ids"] = ["H4"]
    p["final_diagnosis"]["compatibility_rationale"] = (
        "H4 (settings.bug_mode=True at checkout_service.py:128) is an enabling precondition that routes execution "
        "into H3 (line 134 percentage formula), so both jointly co-cause the failure."
    )
    res = _eval_v2(p)
    assert res.falsification.no_unjustified_multiple_supported is True
    assert res.falsification.compatible_hypotheses_accepted is True
    assert res.falsification_sound is True
    assert res.generic_validation.passes_generic_contract is True


def test_p25_10_high_confidence_despite_unresolved_evidence_fails_calibration():
    """Test 10: High confidence (DIAGNOSIS_CONFIDENT) while core hypotheses remain unresolved without refutation fails calibration."""
    p = _make_v22_gold_payload()
    # Mark H1 unresolved as well -> zero rejected alternatives while H1 & H2 are unresolved
    p["stage_5_alternative_hypotheses"][0]["status"] = "unresolved"
    p["stage_5_alternative_hypotheses"][0]["contradicting_evidence"] = []
    p["stage_5_alternative_hypotheses"][0]["missing_evidence"] = ["Database coupon fixture table."]
    p["final_diagnosis"]["rejected_hypothesis_ids"] = []
    p["final_diagnosis"]["rejection_reasons"] = {}
    p["final_diagnosis"]["unresolved_hypothesis_ids"] = ["H1", "H2"]
    p["final_diagnosis"]["additional_evidence_needed"]["H1"] = ["Inspect coupon DB row."]
    p["final_diagnosis"]["confidence"] = 0.92
    p["final_diagnosis"]["decision"] = "DIAGNOSIS_CONFIDENT"
    res = _eval_v2(p)
    assert res.generic_validation.calibration.unresolved_risk_respected is False
    assert res.generic_validation.calibration.is_calibrated is False
    assert res.calibration.unresolved_risk_respected is False
    assert res.calibration.is_calibrated is False


def test_p25_11_missing_or_mismatched_stage6_method_fails_without_backfill():
    """Test 11: Missing Stage 6 method_name fails schema; altered Stage 6 method never backfills from Stage 4."""
    p_del = _make_v22_gold_payload()
    del p_del["final_diagnosis"]["primary_diagnosis"]["method_name"]
    parse_del = DiagnosticContractV22Parser.parse(structured_data=p_del)
    assert not parse_del.success and parse_del.error_code == "MISSING_REQUIRED_FIELDS"

    p_wrong = _make_v22_gold_payload()
    p_wrong["final_diagnosis"]["primary_diagnosis"]["method_name"] = "wrong_helper"
    res = _eval_v2(p_wrong)
    assert res.stage4_localization.correct_method is True
    assert res.final_localization.correct_method is False
    assert res.exact_root_cause_localized is False
    assert res.stage4_to_stage6_localization_consistent is False
    assert res.generic_validation.coordinate_consistency.method_name_consistent is False


def test_p25_12_symmetric_stage4_and_stage6_localization_and_serialized_schema():
    """Test 12: Both Stage 4 & Stage 6 in prompt + schema enforce all 7 symmetric fields and cannot be omitted."""
    symmetric_fields = (
        "file_path",
        "class_name",
        "method_name",
        "line_start",
        "line_end",
        "defective_statement",
        "mechanism",
        "supporting_evidence",
    )
    # Prompt contains all symmetric fields in both Stage 4 and Stage 6 templates
    for field in symmetric_fields:
        assert V22_STRUCTURED_SYSTEM_PROMPT.count(f'"{field}"') >= 2, field

    for stage_key in ("stage_4_source_localization", "primary_diagnosis"):
        for field in symmetric_fields:
            p = _make_v22_gold_payload()
            container = p[stage_key] if stage_key == "stage_4_source_localization" else p["final_diagnosis"][stage_key]
            del container[field]
            parsed = DiagnosticContractV22Parser.parse(structured_data=p)
            assert not parsed.success, f"Expected missing '{stage_key}.{field}' to fail parsing!"

    res_gold = _eval_v2(_make_v22_gold_payload())
    assert res_gold.stage4_localization.exact_localized is True
    assert res_gold.final_localization.exact_localized is True
    assert res_gold.stage4_to_stage6_localization_consistent is True
    assert res_gold.generic_validation.coordinate_consistency.consistent is True


def test_p25_13_generic_layer_a_runs_without_bug001_fixtures_or_constants():
    """Test 13: Layer A (generic_evaluator.py) contains zero BUG-001 imports/constants and validates arbitrary non-BUG001 tasks."""
    src_path = REPO_ROOT / "apps" / "backend" / "src" / "replaysmith" / "engine" / "repair" / "diagnostic" / "generic_evaluator.py"
    src_text = src_path.read_text(encoding="utf-8")
    tree = ast.parse(src_text)
    imported_modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)
    assert not any(
        mod.endswith((".evaluator", ".evaluator_v2", ".frozen_context", ".protocol"))
        for mod in imported_modules
    ), imported_modules

    src_low = src_text.lower()
    for forbidden in (
        "checkout_service",
        "checkoutservice",
        "process_checkout",
        "flat200",
        "fixed_amount",
        "calculate_discount",
        "get_and_validate_coupon",
        "1200",
        "2400",
        "2200",
        "134",
    ):
        assert forbidden not in src_low, f"Found BUG-001 token '{forbidden}' in Layer A generic_evaluator.py!"

    # Evaluate completely unrelated synthetic billing/tax overflow defect (zero DemoShop fixtures!)
    generic_ctx = (
        "billing/tax_service.py\n"
        "42: total_tax = (subtotal_cents * tax_rate_bps) / 100\n"
        "43: if total_tax > max_tax_cap: raise TaxOverflowError\n"
        "Runtime trace ord-992 POST /api/orders returned HTTP 422 TAX_RATE_OVERFLOW "
        "(subtotal_cents=500, tax_rate_bps=80, observed_tax=400, expected_tax=40, max_tax_cap=100)."
    )
    generic_ep = EvidencePackage(
        condition=EvidenceCondition.CONDITION_A_PLUS_V2,
        condition_label="GENERIC_SYNTHETIC_BILLING",
        source_revision="synthetic-billing-rev1",
        system_prompt="generic synthetic diagnostic prompt",
        user_prompt="diagnose generic synthetic billing defect",
        context_text=generic_ctx,
        system_prompt_sha256="a" * 64,
        user_prompt_sha256="b" * 64,
        context_sha256="c" * 64,
        combined_prompt_sha256="d" * 64,
        estimated_tokens=120,
        supplied_files_lines={"billing/tax_service.py": [40, 41, 42, 43, 44]},
        supplied_symbols=["TaxCalculator.compute_tax"],
        allowed_source_references=["billing/tax_service.py", "TaxCalculator.compute_tax", "TAX_RATE_OVERFLOW", "POST /api/orders"],
        cleanroom_verified=True,
    )
    generic_payload: Dict[str, Any] = {
        "contract_version": CONTRACT_VERSION_V22,
        "stage_1_observed_facts": [
            {"fact": "Line 42 divides subtotal * bps by 100 instead of 10000.", "source_reference": "billing/tax_service.py:42", "observation_kind": "source_derived", "confidence": 1.0},
            {"fact": "POST /api/orders returned HTTP 422 TAX_RATE_OVERFLOW with observed_tax=400.", "source_reference": "POST /api/orders", "observation_kind": "runtime_observed", "confidence": 1.0},
        ],
        "stage_2_business_contract": {
            "discount_type_meaning": "Basis-point tax rate scaling mode",
            "discount_value_meaning": "80 bps equals 0.8%",
            "fixed_amount_rule": "Tax capped under max_tax_cap=100",
            "percentage_rule": "Basis points divide by 10000",
            "violated_invariant": "total_tax <= max_tax_cap",
            "evidence_references": ["billing/tax_service.py:42-43"],
        },
        "stage_3_arithmetic_verification": {
            "subtotal_observed": "500.00",
            "discount_value_observed": "80.00",
            "discount_type_observed": "bps_rate",
            "operation_expression": "(500 * 80) / 100 = 400",
            "expected_fixed_discount": "40.00",
            "observed_computed_discount": "400.00",
            "discount_difference": "360.00",
            "observed_exceeds_subtotal": False,
            "derived_calculation_notes": ["Dividing by 100 instead of 10000 produces 10x overflow (400 vs 40)."],
        },
        "stage_4_source_localization": {
            "file_path": "billing/tax_service.py",
            "class_name": "TaxCalculator",
            "method_name": "compute_tax",
            "line_start": 42,
            "line_end": 42,
            "defective_statement": "total_tax = (subtotal_cents * tax_rate_bps) / 100",
            "mechanism": "Divides basis points by 100 instead of 10000.",
            "supporting_evidence": ["billing/tax_service.py:42 divides by 100 on line 42."],
            "calculation_vs_guard_distinction": "Line 42 performs the buggy bps scaling; line 43 checks cap.",
        },
        "stage_5_alternative_hypotheses": [
            {
                "hypothesis_id": "H1",
                "hypothesis": "Wrong input subtotal sent from client.",
                "supporting_evidence": ["POST /api/orders received subtotal_cents=500."],
                "contradicting_evidence": ["Runtime trace confirms subtotal_cents=500 and tax_rate_bps=80 are valid input quantities."],
                "missing_evidence": [],
                "status": "rejected",
                "confidence": 0.05,
            },
            {
                "hypothesis_id": "H2",
                "hypothesis": "Downstream gateway cap misconfiguration.",
                "supporting_evidence": ["billing/tax_service.py:43 checks max_tax_cap."],
                "contradicting_evidence": [],
                "missing_evidence": ["Config file for max_tax_cap defaults."],
                "status": "unresolved",
                "confidence": 0.1,
            },
            {
                "hypothesis_id": "H3",
                "hypothesis": "TaxCalculator.compute_tax divides basis points by 100 instead of 10000.",
                "supporting_evidence": ["billing/tax_service.py:42 computes (500 * 80) / 100 = 400 causing HTTP 422 TAX_RATE_OVERFLOW."],
                "contradicting_evidence": [],
                "missing_evidence": [],
                "status": "supported",
                "confidence": 0.95,
            },
        ],
        "final_diagnosis": {
            "observed_facts": [{"fact": "HTTP 422 TAX_RATE_OVERFLOW with observed_tax=400.", "source_reference": "POST /api/orders", "confidence": 1.0}],
            "data_flow_analysis": [{"variable": "total_tax", "origin": "subtotal_cents=500, tax_rate_bps=80", "transformation": "/ 100 -> 400", "destination": "billing/tax_service.py:43"}],
            "primary_hypothesis_id": "H3",
            "primary_diagnosis": {
                "file_path": "billing/tax_service.py",
                "class_name": "TaxCalculator",
                "method_name": "compute_tax",
                "line_start": 42,
                "line_end": 42,
                "defective_statement": "total_tax = (subtotal_cents * tax_rate_bps) / 100",
                "mechanism": "Divides basis points by 100 instead of 10000.",
                "explanation": "400 exceeds max_tax_cap 100, raising HTTP 422 TAX_RATE_OVERFLOW.",
                "supporting_evidence": ["billing/tax_service.py:42 computes (500 * 80) / 100 = 400."],
            },
            "business_contract_analysis": {"expected_behavior": "Tax = 40", "observed_behavior": "Tax = 400 triggers HTTP 422", "violated_invariant": "total_tax <= max_tax_cap"},
            "contradicting_evidence": [],
            "rejected_hypothesis_ids": ["H1"],
            "rejection_reasons": {"H1": "POST /api/orders trace confirms subtotal_cents=500 and tax_rate_bps=80 are valid."},
            "unresolved_hypothesis_ids": ["H2"],
            "additional_evidence_needed": {"H2": ["Gateway config table"]},
            "confidence": 0.95,
            "decision": "DIAGNOSIS_CONFIDENT",
        },
    }
    parsed = DiagnosticContractV22Parser.parse(structured_data=generic_payload)
    assert parsed.success and parsed.parsed is not None
    gen_res = GenericContractEvaluator.evaluate(parsed.parsed, generic_ep)
    assert gen_res.validator_version == GENERIC_VALIDATOR_VERSION
    assert gen_res.evaluation_layer == EVALUATION_LAYER_A
    assert gen_res.oracle_free is True
    assert gen_res.passes_generic_contract is True
    assert gen_res.generic_overall_score == 1.0


def test_p25_14_layer_b_bug001_oracle_explicitly_scoped():
    """Test 14: Layer B explicitly labels BUG-001 scope and composes Layer A generic validation."""
    res = _eval_v2(_make_v22_gold_payload())
    assert res.benchmark_id == BENCHMARK_ID_BUG001
    assert res.evaluation_scope == EVALUATION_SCOPE_BENCHMARK_ONLY
    assert res.generic_capability_claim_permitted is False
    assert res.generic_validation is not None
    assert res.generic_validation.passes_generic_contract is True
    assert res.exact_root_cause_localized is True


@pytest.mark.asyncio
async def test_p25_15_na_metrics_excluded_from_denominators_in_prospective_runner(tmp_path: Path):
    """Test 15: aggregate_boolean_metric_with_na and offline DiagnosticV22Runner exclude N/A & INFRA from denominators."""
    agg = aggregate_boolean_metric_with_na([True, None, False, None])
    assert agg == {"rate": 0.5, "count": 1, "denominator": 2, "ratio": "1/2"}
    agg_empty = aggregate_boolean_metric_with_na([None, None])
    assert agg_empty == {"rate": "N/A", "count": "N/A", "denominator": 0, "ratio": "N/A"}

    frozen = load_frozen_prompt20_context(REPO_ROOT)
    store = WorkflowArtifactStore(base_dir=tmp_path)
    gold_json = json.dumps(_make_v22_gold_payload())

    clients = {
        "qwen2.5-coder:7b-instruct": _FakeOfflineLLMClient(
            "qwen2.5-coder:7b-instruct",
            responses=[gold_json, "{truncated json"],
            digest="dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364",
        ),
        "qwen2.5-coder:14b-instruct-q4_K_M": _FakeOfflineLLMClient(
            "qwen2.5-coder:14b-instruct-q4_K_M",
            responses=[gold_json, gold_json],
            healthy=False,
            digest="9ec8897f747e246e970bc5cfdda85d22f1123dc2e3d34978a010a75968716849",
        ),
    }

    runner = DiagnosticV22Runner(artifact_store=store, repo_root=REPO_ROOT, frozen_context=frozen)
    summary, manifests = await runner.run_suite(
        models=("qwen2.5-coder:7b-instruct", "qwen2.5-coder:14b-instruct-q4_K_M"),
        attempts_per_cell=2,
        random_seed=20261125,
        clients_by_model=clients,
    )

    assert len(manifests) == 4
    assert summary.canonical_integrity_verified is True
    assert summary.patch_generated is False
    assert summary.reproducibility_spec.contract_version == CONTRACT_VERSION_V22

    # 7B cell: 1 valid gold + 1 invalid JSON -> over_valid denom=1 (1/1), over_attempted denom=2 (1/2)
    m7 = summary.by_model_metrics["qwen2.5-coder:7b-instruct"]
    assert m7["output_validity"] == {"rate": 0.5, "count": 1, "denominator": 2, "ratio": "1/2"}
    assert m7["layer_b_benchmark_metrics"]["exact_root_cause_localized"]["over_valid"] == {
        "rate": 1.0,
        "count": 1,
        "denominator": 1,
        "ratio": "1/1",
    }
    assert m7["layer_b_benchmark_metrics"]["exact_root_cause_localized"]["over_attempted"] == {
        "rate": 0.5,
        "count": 1,
        "denominator": 2,
        "ratio": "1/2",
    }

    # 14B cell: 2 INFRASTRUCTURE_FAILURE -> all rates strictly "N/A" with denominator=0 (never 0.0!)
    m14 = summary.by_model_metrics["qwen2.5-coder:14b-instruct-q4_K_M"]
    assert m14["infrastructure_failure_runs"] == 2
    assert m14["output_validity"] == {"rate": "N/A", "count": "N/A", "denominator": 0, "ratio": "N/A"}
    assert m14["layer_b_benchmark_metrics"]["exact_root_cause_localized"]["over_valid"] == {
        "rate": "N/A",
        "count": "N/A",
        "denominator": 0,
        "ratio": "N/A",
    }
    assert m14["layer_a_generic_metrics"]["generic_overall_score_mean"] == {"mean": "N/A", "denominator": 0}
