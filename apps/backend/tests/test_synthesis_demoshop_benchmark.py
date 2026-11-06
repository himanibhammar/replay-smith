"""End-to-end empirical research benchmark evaluating Automated Regression Test Synthesis on DemoShop BUG-001."""

import logging
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer
from replaysmith.engine.replay.environment.local_adapter import LocalProcessEnvironmentAdapter
from replaysmith.engine.synthesis.models.synthesis_report import SynthesisConfiguration
from replaysmith.engine.synthesis.models.verification import VerificationOutcome
from replaysmith.engine.synthesis.services.synthesis_service import SynthesisService

logger = logging.getLogger("replaysmith.benchmark.synthesis")
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest.mark.asyncio
async def test_demoshop_regression_test_synthesis_benchmark(tmp_path: Path):
    """
    Empirical research evaluation of Automated Regression Test Synthesis on DemoShop BUG-001.

    Benchmark Configuration:
    - Failing HAR Archive: demoshop_coupon_benchmark.har
    - Target Defect: Coupon discount calculation arithmetic defect (FLAT200 * item_count)
    - Structural Failure Fingerprint H*: d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3
    - ReplayDD 1-Minimal Interaction Set: [i0, i3, i4, i7, i8]
        i0: POST /api/v1/auth/login        (SETUP: Establishes session bearer token)
        i3: POST /api/v1/cart/items        (SETUP: Adds keyboard ₹1000)
        i4: POST /api/v1/cart/items        (SETUP: Adds desk mat ₹200 -> subtotal ₹1200)
        i7: POST /api/v1/cart/apply-coupon (TRIGGER: Applies coupon FLAT200)
        i8: POST /api/v1/checkout          (SYMPTOM: Invoice calculation and checkout)

    Core Research Invariant:
    The EXACT SAME synthesized test file must:
    1. FAIL on the buggy application variant (BUG_MODE=True) due to invariant violation.
    2. PASS 100% cleanly on the fixed application variant (BUG_MODE=False).
    3. Demonstrate zero flakiness across N=5 repeated executions (flakiness_score = 0.0).
    4. Assert intended business invariants (discount <= subtotal, status 201), NEVER asserting HTTP 500.
    """
    store_dir = tmp_path / "benchmark_synthesis_store"
    store = WorkflowArtifactStore(base_dir=store_dir)

    # 1. Ingest and normalize HAR trace
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_content = har_path.read_text(encoding="utf-8")
    ingest_svc = WorkflowIngestionService(store=store)
    ingest_res = ingest_svc.ingest_har(
        har_content, name="DemoShop Synthesis Benchmark", persist=True
    )
    assert ingest_res.workflow is not None
    wf_id = ingest_res.workflow_id

    # 2. Analyze value graph and generate workflow template
    analyzer = WorkflowValueAnalyzer(artifact_store=store)
    _, template = analyzer.analyze_by_id(wf_id, persist=True)
    assert len(template.interactions) == 9

    target_hash = "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3"
    int_ids = [i.interaction_id for i in template.interactions]

    # Retained 1-minimal subset from ReplayDD
    minimized_ids = [int_ids[0], int_ids[3], int_ids[4], int_ids[7], int_ids[8]]

    # 3. Setup isolated environments for Buggy and Fixed variants
    # Use distinct local ports to avoid collision
    buggy_env = LocalProcessEnvironmentAdapter(port=8031)
    fixed_env = LocalProcessEnvironmentAdapter(port=8032)

    await buggy_env.start(bug_mode=True)
    await fixed_env.start(bug_mode=False)

    ready_buggy = await buggy_env.wait_ready(timeout_seconds=15.0)
    ready_fixed = await fixed_env.wait_ready(timeout_seconds=15.0)
    assert ready_buggy, "Buggy environment failed to start and report healthy."
    assert ready_fixed, "Fixed environment failed to start and report healthy."

    try:
        # 4. Synthesize regression test with dual verification (N=5 repetitions)
        service = SynthesisService(artifact_store=store)
        cfg = SynthesisConfiguration(
            test_framework="pytest",
            output_async=True,
            include_traceability_comments=True,
            enable_verification=True,
            verification_repetitions=5,
        )

        logger.info("=== RUNNING DEMOSHOP REGRESSION TEST SYNTHESIS BENCHMARK ===")
        report = await service.synthesize_regression_test(
            workflow_id=wf_id,
            target_failure_hash=target_hash,
            config=cfg,
            candidate_interaction_ids=minimized_ids,
            authorized_target_origin="http://127.0.0.1:8031",
            buggy_environment=buggy_env,
            fixed_environment=fixed_env,
            persist_report=True,
        )

        # 5. Verify Test Structure and Quality
        assert report is not None
        assert report.synthesis_id.startswith("synth-")
        assert report.workflow_id == wf_id
        assert report.target_failure_hash == target_hash

        # Step count must equal 5 (1-minimal trace)
        assert len(report.test_case.steps) == 5
        assert report.test_case.name.startswith("test_regression_")

        # Traceability: Original interaction IDs and methods must be documented
        assert int_ids[0] in report.generated_code
        assert int_ids[3] in report.generated_code
        assert int_ids[4] in report.generated_code
        assert int_ids[7] in report.generated_code
        assert int_ids[8] in report.generated_code

        # Dynamic variable rebinding: auth token dynamically captured and rebound
        assert "context['auth_token']" in report.generated_code
        assert "Bearer {context['auth_token']}" in report.generated_code

        # Safety: Production secrets must not be hardcoded
        assert "AlicePassword123!" not in report.generated_code or "os.environ" in report.generated_code

        # Anti-pattern check: Must NEVER assert HTTP 500 error
        assert "resp_4.status_code == 500" not in report.generated_code
        assert "response.status_code == 500" not in report.generated_code
        assert not any(
            a.expected_value == 500 for a in report.test_case.assertions
        )

        # Business Invariant check: Must assert 201 Created and financial constraints on checkout
        assert "resp_4.status_code == 201" in report.generated_code
        assert "float(data_4.get('discount_amount', 0)) <= float(data_4.get('subtotal', 0))" in report.generated_code
        assert "float(data_4.get('total_amount', 0)) == round" in report.generated_code

        # 6. Verify Dual Buggy/Fixed Verification Results
        verif = report.verification
        assert verif is not None
        assert verif.outcome == VerificationOutcome.SUCCESS
        assert verif.is_discriminating is True
        assert verif.flakiness_score == 0.0

        # Buggy runs: All 5 MUST fail on the target defect
        assert len(verif.buggy_runs) == 5
        for idx, run in enumerate(verif.buggy_runs):
            assert run.variant == "buggy"
            assert not run.passed, f"Buggy run {idx} unexpectedly passed!"
            assert run.exit_code != 0
            assert "HTTP 500" in (run.failure_reason or "") or "201" in (run.failure_reason or "")

        # Fixed runs: All 5 MUST pass cleanly on the exact same test file
        assert len(verif.fixed_runs) == 5
        for idx, run in enumerate(verif.fixed_runs):
            assert run.variant == "fixed"
            assert run.passed, f"Fixed run {idx} unexpectedly failed with reason: {run.failure_reason}"
            assert run.exit_code == 0
            assert run.failure_reason is None

        # 7. Quality Metrics Evaluation
        quality = report.quality_metrics
        assert quality.overall_quality == "HIGH"
        assert quality.discriminating_power is True
        assert quality.flakiness_score == 0.0
        assert quality.interaction_coverage_ratio == 1.0
        assert quality.invariant_coverage_score > 0.0
        assert not any("HTTP 500" in r for r in quality.quality_reasons)

        # 8. Artifact Persistence & File Integrity
        assert report.generated_file_path is not None
        test_file = Path(report.generated_file_path)
        assert test_file.exists()
        saved_code = test_file.read_text(encoding="utf-8")
        assert saved_code == report.generated_code

        # Reload report from disk through fresh store instance
        reloaded_store = WorkflowArtifactStore(base_dir=store_dir)
        reloaded_report = reloaded_store.load_synthesis_report(report.synthesis_id)
        assert reloaded_report is not None
        assert reloaded_report.synthesis_id == report.synthesis_id
        assert reloaded_report.verification.outcome == VerificationOutcome.SUCCESS
        assert reloaded_report.verification.is_discriminating is True
        assert reloaded_report.quality_metrics.overall_quality == "HIGH"

        logger.info(
            "Benchmark successfully completed: Synthesized %s, verified across 10 live runs (5 buggy / 5 fixed), "
            "flakiness=%.2f, quality=%s.",
            report.synthesis_id,
            verif.flakiness_score,
            quality.overall_quality,
        )

    finally:
        await buggy_env.stop()
        await fixed_env.stop()
        await buggy_env.cleanup()
        await fixed_env.cleanup()
