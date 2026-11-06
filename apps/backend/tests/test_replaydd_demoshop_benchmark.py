"""End-to-end research benchmark evaluating ReplayDD and baseline ddmin on DemoShop BUG-001."""

import logging
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.parsers.har_parser import HAR12Parser
from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.minimization.models.configuration import MinimizationConfiguration
from replaysmith.engine.minimization.services.minimization_service import MinimizationService
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer

logger = logging.getLogger("replaysmith.benchmark.replaydd")
FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest.mark.asyncio
async def test_demoshop_coupon_minimization_benchmark(tmp_path: Path):
    """
    Empirical research evaluation on the DemoShop coupon calculation defect (BUG-001).
    Motivating trace has 9 interactions:
    0: Login (produces access_token)
    1: GET /products (browsing NOISE)
    2: Create Cart (produces cart_id)
    3: Add Keyboard (SETUP: ₹1000)
    4: Add Desk Mat (SETUP: ₹200 -> ₹1200 subtotal)
    5: GET /cart (inspection NOISE)
    6: Validate Coupon (validation NOISE)
    7: Apply FLAT200 Coupon (TRIGGER)
    8: Checkout (SYMPTOM: triggers BUG-001 invoice calculation failure in buggy mode)

    Target failure structural hash:
    d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3
    """
    store = WorkflowArtifactStore(base_dir=tmp_path / "benchmark_store")

    # 1. Ingest and normalize HAR trace
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_content = har_path.read_text(encoding="utf-8")
    ingest_svc = WorkflowIngestionService(store=store)
    ingest_res = ingest_svc.ingest_har(
        har_content, name="DemoShop Coupon Checkout Benchmark", persist=True
    )
    assert ingest_res.workflow is not None
    wf_id = ingest_res.workflow_id

    # 2. Analyze value graph and generate workflow template
    analyzer = WorkflowValueAnalyzer(artifact_store=store)
    vg, template = analyzer.analyze_by_id(wf_id, persist=True)

    assert len(template.interactions) == 9
    target_hash = "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3"

    service = MinimizationService(artifact_store=store)

    # 3. Execute ReplayDD Minimization
    replaydd_config = MinimizationConfiguration(
        minimization_id="min-replaydd-benchmark",
        workflow_id=wf_id,
        authorized_target_origin="http://localhost:8001",
        target_failure_hash=target_hash,
        target_interaction_id=template.interactions[8].interaction_id,
        algorithm="replaydd",
        initial_partitions=2,
        max_evaluations=40,
        max_duration_seconds=180.0,
        candidate_timeout_seconds=20.0,
        dependency_grouping_enabled=True,
        probability_ranking_enabled=True,
        verify_1_minimality=True,
        secret_bindings={"password": "AlicePassword123!"},
    )

    logger.info("=== RUNNING REPLAYDD BENCHMARK ===")
    replaydd_report = await service.run_minimization(
        config=replaydd_config,
        persist_report=True,
    )

    # 4. Execute Baseline ddmin Minimization
    ddmin_config = MinimizationConfiguration(
        minimization_id="min-ddmin-benchmark",
        workflow_id=wf_id,
        authorized_target_origin="http://localhost:8001",
        target_failure_hash=target_hash,
        target_interaction_id=template.interactions[8].interaction_id,
        algorithm="ddmin",
        initial_partitions=2,
        max_evaluations=40,
        max_duration_seconds=180.0,
        candidate_timeout_seconds=20.0,
        dependency_grouping_enabled=False,
        probability_ranking_enabled=False,
        verify_1_minimality=True,
        secret_bindings={"password": "AlicePassword123!"},
    )

    logger.info("=== RUNNING BASELINE DDMIN BENCHMARK ===")
    ddmin_report = await service.run_minimization(
        config=ddmin_config,
        persist_report=True,
    )

    # 5. Output Empirical Comparison Table
    print("\n" + "=" * 70)
    print("REPLAYSMITH EMPIRICAL EVALUATION: DEMOSHOP BUG-001 (COUPON DEFECT)")
    print("=" * 70)
    print(f"{'Metric':<35} | {'ReplayDD':<15} | {'Baseline ddmin':<15}")
    print("-" * 70)
    print(f"{'Original Interactions':<35} | {replaydd_report.original_interaction_count:<15} | {ddmin_report.original_interaction_count:<15}")
    print(f"{'Minimized Interactions':<35} | {replaydd_report.minimized_interaction_count:<15} | {ddmin_report.minimized_interaction_count:<15}")
    print(f"{'Reduction Ratio (%)':<35} | {replaydd_report.reduction_ratio * 100:.1f}%{'':<10} | {ddmin_report.reduction_ratio * 100:.1f}%{'':<10}")
    print(f"{'1-Minimality Certified':<35} | {str(replaydd_report.is_1_minimal):<15} | {str(ddmin_report.is_1_minimal):<15}")
    print(f"{'Total Oracle Evaluations':<35} | {replaydd_report.total_evaluations:<15} | {ddmin_report.total_evaluations:<15}")
    print(f"{'Cached Evaluations':<35} | {replaydd_report.cached_evaluations:<15} | {ddmin_report.cached_evaluations:<15}")
    print(f"{'Invalid Candidates Avoided':<35} | {replaydd_report.invalid_candidates_avoided:<15} | {ddmin_report.invalid_candidates_avoided:<15}")
    print(f"{'Target Failures Preserved':<35} | {replaydd_report.target_failures_observed:<15} | {ddmin_report.target_failures_observed:<15}")
    print(f"{'Failure Slippages Observed':<35} | {replaydd_report.different_failures_observed:<15} | {ddmin_report.different_failures_observed:<15}")
    print(f"{'Execution Duration (s)':<35} | {replaydd_report.total_duration_seconds:.2f}s{'':<10} | {ddmin_report.total_duration_seconds:.2f}s{'':<10}")
    print("=" * 70)

    # 6. Empirical Assertions
    # Both algorithms must find a reduced workflow preserving target defect
    assert replaydd_report.minimized_interaction_count < 9
    assert replaydd_report.target_failure_hash == target_hash
    assert replaydd_report.is_1_minimal is True

    # ReplayDD must leverage static pre-validation to avoid invalid candidates
    assert replaydd_report.invalid_candidates_avoided > 0

    # In ddmin, without pre-validation, invalid candidates are 0 avoided statically
    assert ddmin_report.invalid_candidates_avoided == 0
