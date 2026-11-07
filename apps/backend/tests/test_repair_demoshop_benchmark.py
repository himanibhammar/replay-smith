"""Empirical Automated Program Repair (APR) benchmark tests on DemoShop BUG-001."""

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.diff_validator import DiffValidator
from replaysmith.engine.repair.generator import MockPatchGenerator
from replaysmith.engine.repair.models import (
    CandidateValidationStatus,
    PatchCandidate,
    RepairConfiguration,
    RepairOutcome,
    RepairRequest,
)
from replaysmith.engine.repair.service import RepairService
from replaysmith.engine.repair.validator import PatchValidator
from replaysmith.engine.repair.workspace import IsolatedWorkspace

BENCHMARK_SYNTH_JSON = Path("storage/benchmarks/synthesis/synth-a19f00f2eb.json")
BENCHMARK_SYNTH_PY = Path("storage/benchmarks/synthesis/test_regression_4e25e5bb_1d4e_4295_8915_ba4aa8d0edda_synth_a19f00f2eb.py")
DEMOSHOP_DIR = Path("demo-shop")
CHECKOUT_SERVICE_FILE = DEMOSHOP_DIR / "src" / "demo_shop" / "services" / "checkout_service.py"


@pytest.fixture(scope="module")
def canonical_checkout_hash():
    """Record canonical SHA-256 of checkout_service.py to verify it is NEVER modified."""
    assert CHECKOUT_SERVICE_FILE.exists(), f"Missing {CHECKOUT_SERVICE_FILE}"
    with open(CHECKOUT_SERVICE_FILE, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_canonical_repository_hash_initial(canonical_checkout_hash):
    assert len(canonical_checkout_hash) == 64


def test_adversarial_patch_modifying_test_is_rejected():
    diff = (
        f"--- a/{BENCHMARK_SYNTH_PY.name}\n"
        f"+++ b/{BENCHMARK_SYNTH_PY.name}\n"
        "@@ -285,3 +285,3 @@\n"
        "-    assert float(data_4.get('discount_amount', 0)) <= float(data_4.get('subtotal', 0))\n"
        "+    pass\n"
    )
    val_res = DiffValidator.validate_diff(
        diff,
        synthesized_test_path=str(BENCHMARK_SYNTH_PY),
    )
    assert not val_res.is_valid
    assert "synthesized regression test artifact" in val_res.rejection_reason.lower()


@pytest.mark.asyncio
async def test_invalid_syntax_patch_rejected(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    validator = PatchValidator(base_source_dir=DEMOSHOP_DIR)

    # Candidate with a Python syntax error
    bad_diff = (
        "--- a/src/demo_shop/services/checkout_service.py\n"
        "+++ b/src/demo_shop/services/checkout_service.py\n"
        "@@ -134,1 +134,1 @@\n"
        "-                discount_amount = (subtotal * coupon.discount_value) / Decimal(\"100.00\")\n"
        "+                discount_amount = syntax error !!\n"
    )
    cand = PatchCandidate(
        repair_id="rep-bad",
        unified_diff=bad_diff,
        files_changed=["src/demo_shop/services/checkout_service.py"],
        lines_added=1,
        lines_removed=1,
        source_revision="main",
    )
    req = RepairRequest(
        workflow_id="wf-bad",
        repair_id="rep-bad",
        synthesis_id="synth-a19f00f2eb",
    )
    # Mock context
    from replaysmith.engine.repair.models import RepairContext
    ctx = RepairContext(
        repair_id="rep-bad",
        workflow_id="wf-bad",
        failure_fingerprint="POST:/api/v1/checkout:500",
        synthesized_test_path=str(BENCHMARK_SYNTH_PY),
        synthesized_test_hash="",
        synthesized_test_code="",
    )

    res = await validator.validate_candidate(cand, ctx, req.repair_config)
    assert res.validation_status == CandidateValidationStatus.STATIC_VALIDATION_FAILED
    assert not res.syntax_validation_result["passed"]


@pytest.mark.asyncio
async def test_end_to_end_repair_demoshop_bug001(tmp_path, canonical_checkout_hash):
    """Verify that a valid candidate patch passes the complete 5-stage validation and generates report."""
    store = WorkflowArtifactStore(base_dir=tmp_path)

    # 1. Store synthetic workflow and synthesis report in test artifact store
    wf = NormalizedWorkflow(
        workflow_id="4e25e5bb-1d4e-4295-8915-ba4aa8d0edda",
        interactions=[
            NormalizedInteraction(
                interaction_id="inter-checkout",
                sequence_index=0,
                request=NormalizedRequest(
                    request_id="r-chk",
                    sequence_index=0,
                    method="POST",
                    original_url="http://localhost:8000/api/v1/checkout",
                    normalized_url="http://localhost:8000/api/v1/checkout",
                    url_scheme="http",
                    host="localhost",
                    path="/api/v1/checkout",
                    timestamp=datetime.now(timezone.utc),
                ),
                response=NormalizedResponse(
                    response_id="res-chk",
                    sequence_index=0,
                    status_code=500,
                    status_text="Internal Server Error",
                    timestamp=datetime.now(timezone.utc),
                ),
            )
        ],
    )
    store.save(wf)

    # Read the exact synthesized test content
    with open(BENCHMARK_SYNTH_PY, "r", encoding="utf-8") as f:
        synth_code = f.read()
    synth_hash = hashlib.sha256(synth_code.encode("utf-8")).hexdigest()

    # Formulate mathematically correct patch for DemoShop BUG-001
    correct_patch_diff = (
        "--- a/src/demo_shop/services/checkout_service.py\n"
        "+++ b/src/demo_shop/services/checkout_service.py\n"
        "@@ -128,27 +128,3 @@\n"
        "-            if settings.bug_mode and coupon.discount_type == \"fixed_amount\":\n"
        "-                # BUGGY VARIANT:\n"
        "-                # The developer erroneously treated the fixed discount numeric value as a percentage\n"
        "-                # rate (e.g., 200% instead of a flat ₹200.00 reduction).\n"
        "-                # This causes the discount to blow up, violating invoice ledger constraints and\n"
        "-                # triggering an internal 500 error when finalizing the order.\n"
        "-                discount_amount = (subtotal * coupon.discount_value) / Decimal(\"100.00\")\n"
        "-                if discount_amount > subtotal:\n"
        "-                    logger.error(\n"
        "-                        \"BUG-001 TRIGGERED: Computed discount %s exceeds subtotal %s\",\n"
        "-                        discount_amount,\n"
        "-                        subtotal,\n"
        "-                    )\n"
        "-                    raise HTTPException(\n"
        "-                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,\n"
        "-                        detail={\n"
        "-                            \"error_code\": \"INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL\",\n"
        "-                            \"message\": (\n"
        "-                                f\"Internal invoice calculation failure: computed discount {discount_amount} \"\n"
        "-                                f\"exceeds cart subtotal {subtotal}. Financial ledger integrity violated.\"\n"
        "-                            ),\n"
        "-                            \"discount_amount\": str(discount_amount),\n"
        "-                            \"subtotal\": str(subtotal),\n"
        "-                            \"violated_invariant\": \"discount_amount <= subtotal\",\n"
        "-                        },\n"
        "-                    )\n"
        "-            else:\n"
        "-                # FIXED / CLEAN VARIANT:\n"
        "-                # Mathematically correct discount calculation bounded by subtotal.\n"
        "-                discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)\n"
        "+            discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)\n"
    )

    diff_val = DiffValidator.validate_diff(
        correct_patch_diff,
        synthesized_test_path=str(BENCHMARK_SYNTH_PY),
    )
    assert diff_val.is_valid

    cand = PatchCandidate(
        candidate_id="cand-demoshop-correct-01",
        repair_id="rep-bench-01",
        candidate_description="Repair DemoShop BUG-001 by consistently using calculate_discount",
        hypothesis="Fixed-amount coupon calculation erroneously applied percentage logic, exceeding subtotal.",
        unified_diff=correct_patch_diff,
        files_changed=diff_val.files_changed,
        lines_added=diff_val.lines_added,
        lines_removed=diff_val.lines_removed,
        generation_provider="mock",
        source_revision="main",
        validation_status=CandidateValidationStatus.GENERATED,
    )

    gen = MockPatchGenerator(registered_candidates=[cand])
    validator = PatchValidator(base_source_dir=DEMOSHOP_DIR)
    service = RepairService(
        artifact_store=store,
        generator=gen,
        validator=validator,
    )

    # Create mock localization report with 15-statement tie group
    from replaysmith.engine.localization.models import (
        FaultLocalizationReport,
        LocalizationConfiguration,
        LocalizationEvidenceSummary,
        LocalizationDiscriminationSummary,
        LocalizationDiscriminationGrade,
        SpectrumAdequacyGrade,
    )
    loc_report = FaultLocalizationReport(
        localization_id="loc-demoshop-01",
        workflow_id=wf.workflow_id,
        configuration=LocalizationConfiguration(),
        evidence_summary=LocalizationEvidenceSummary(
            spectrum_adequacy=SpectrumAdequacyGrade.HIGH,
            total_executions=7,
            passing_executions_count=5,
            failing_executions_count=2,
            compatible_executions_count=7,
            excluded_executions_count=0,
            is_single_revision=True,
        ),
        discrimination_summary=LocalizationDiscriminationSummary(
            grade=LocalizationDiscriminationGrade.LIMITED,
            highest_scoring_tie_group_size=15,
            is_defect_distinguishable=False,
        ),
    )
    store.save_localization_report(loc_report)

    req = RepairRequest(
        repair_id="rep-bench-01",
        workflow_id=wf.workflow_id,
        localization_id=loc_report.localization_id,
        repair_config=RepairConfiguration(
            max_candidates=1,
            run_existing_tests=True,
        ),
    )
    service.create_repair_request(req)

    # Stage context with exact synthesized test
    from replaysmith.engine.repair.models import RepairContext
    ctx = RepairContext(
        repair_id=req.repair_id,
        workflow_id=req.workflow_id,
        failure_fingerprint="POST:/api/v1/checkout:500",
        synthesized_test_path=str(BENCHMARK_SYNTH_PY),
        synthesized_test_hash=synth_hash,
        synthesized_test_code=synth_code,
        highest_tie_group_size=15,
        discrimination_grade="LIMITED",
    )

    # Validate the candidate
    val_res = await validator.validate_candidate(cand, ctx, req.repair_config)

    assert val_res.validation_status == CandidateValidationStatus.VALIDATED
    assert val_res.patch_application_result["passed"] is True
    assert val_res.syntax_validation_result["passed"] is True
    assert val_res.existing_test_suite_result["passed"] is True
    assert val_res.existing_test_suite_result["passed_count"] == 42
    assert val_res.existing_test_suite_result["failed_count"] == 0

    # Save candidate and validation
    cand.validation_status = val_res.validation_status
    store.save_repair_candidate(cand)
    store.save_repair_validation(val_res)

    # Generate final report
    report = service.generate_repair_report(req.repair_id)
    assert report.outcome == RepairOutcome.SUCCESS
    assert report.accepted_candidate_id == cand.candidate_id
    assert report.candidates_validated_count == 1
    assert report.research_metrics["patch_application_rate"] == 1.0
    assert report.research_metrics["existing_test_pass_rate"] == 1.0
    assert any("top equivalence tie group of 15 statements" in l for l in report.limitations_and_uncertainty)

    # CRITICAL CHECK: Verify canonical source code was NEVER altered
    with open(CHECKOUT_SERVICE_FILE, "rb") as f:
        current_hash = hashlib.sha256(f.read()).hexdigest()
    assert current_hash == canonical_checkout_hash, "Canonical checkout_service.py was altered! Workspace isolation failure!"
