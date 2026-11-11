"""End-to-end empirical research benchmark evaluating Fault Localization on DemoShop BUG-001."""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List
import httpx
import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
from replaysmith.engine.localization.collector.execution_adapter import TargetCoverageAdapter
from replaysmith.engine.localization.models import (
    EvidenceQualityGrade,
    LocalizationConfiguration,
    LocalizationDiscriminationGrade,
    SpectrumAdequacyGrade,
    TestExecutionCoverage,
    TestExecutionOutcome,
)
from replaysmith.engine.localization.reporting.report_generator import (
    FaultLocalizationReportGenerator,
)
from replaysmith.engine.localization.service.localization_service import (
    FaultLocalizationService,
)
from replaysmith.engine.replay.environment.docker_adapter import DockerEnvironmentAdapter
from replaysmith.engine.replay.environment.local_adapter import LocalProcessEnvironmentAdapter

logger = logging.getLogger("replaysmith.benchmark.localization")


@pytest.mark.asyncio
async def test_demoshop_fault_localization_benchmark(tmp_path: Path):
    """
    Empirical research evaluation of Fault Localization on DemoShop BUG-001.

    Benchmark Configuration:
    - Target: DemoShop BUG-001 (Coupon discount calculation arithmetic defect in checkout_service.py)
    - Ground Truth Defect Coordinates:
        File: demo_shop/services/checkout_service.py
        Lines: 128-154 (discount = (subtotal * coupon.discount_value) / 100 -> discount > subtotal -> 500 error)
    - Target Application Revision: replaysmith/demo-shop:latest (BUG_MODE=true)
    - Coverage Instrumentation: In-process line coverage via /api/v1/admin/coverage endpoints
    - Execution Spectra:
        1 Failing Test: Synthesized minimal regression test exercising FLAT200 coupon checkout (fails with 500)
        5 Diverse Passing Tests (same revision):
            1. User Authentication (POST /api/v1/auth/login) -> 200 OK
            2. Product Catalog (GET /api/v1/products, GET /api/v1/products/PROD-001) -> 200 OK
            3. Cart Management (POST /api/v1/cart/items, GET /api/v1/cart) -> 200 OK
            4. Standard Checkout Without Coupon (POST /api/v1/checkout) -> 201 Created
            5. Checkout With Percentage Coupon SAVE10 (POST /api/v1/checkout) -> 201 Created
    """
    store_dir = tmp_path / "benchmark_loc_store"
    store = WorkflowArtifactStore(base_dir=store_dir)
    collector = CoverageCollector()

    # 1. Setup target environment (prefer isolated Docker container)
    use_docker = DockerEnvironmentAdapter.is_docker_available()
    host_port = 8041
    if use_docker:
        logger.info("Docker daemon detected: Running localization benchmark in isolated Docker container.")
        env = DockerEnvironmentAdapter(
            host_port=host_port,
            container_name_prefix="demoshop_loc_bench",
        )
        await env.prepare()
        base_url = await env.start(bug_mode=True)
    else:
        logger.info("Docker daemon not available: Falling back to local process environment.")
        env = LocalProcessEnvironmentAdapter(port=host_port)
        base_url = f"http://127.0.0.1:{host_port}"

    adapter = TargetCoverageAdapter(
        base_url=base_url,
        collector=collector,
    )

    try:
        # Verify coverage availability
        status_info = adapter.check_status()
        assert status_info.get("data", {}).get("available") is True or status_info.get("available") is True, (
            f"Coverage tracking is not available on target {base_url}: {status_info}"
        )

        executions: List[TestExecutionCoverage] = []

        # Helper to reset database between tests
        async def reset_db():
            if hasattr(env, "reset_state"):
                await env.reset_state()
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    login_r = await client.post(
                        f"{base_url}/api/v1/auth/login",
                        json={"email": "admin@demoshop.internal", "password": "AdminPassword123!"},
                    )
                    token = login_r.json()["data"]["access_token"]
                    await client.post(
                        f"{base_url}/api/v1/admin/reset",
                        headers={"Authorization": f"Bearer {token}"},
                    )

        # ----------------------------------------------------------------------
        # TEST 1A: FAILING TEST 1 - Checkout with FLAT200 Coupon (Cart A: Alice)
        # ----------------------------------------------------------------------
        await reset_db()
        sess_fail_a = "sess_fail_cart_a"
        adapter.start_coverage(session_id=sess_fail_a)

        fail_outcome_a = TestExecutionOutcome.FAILED
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Login Alice
            login_r = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            token = login_r.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            # Add items: product_id 1 (1000) and product_id 4 (200) -> subtotal 1200
            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 1, "quantity": 1}, headers=headers)
            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 4, "quantity": 1}, headers=headers)

            # Apply FLAT200
            await client.post(f"{base_url}/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=headers)

            # Checkout -> Triggers BUG-001 (500 Internal Server Error)
            checkout_r = await client.post(
                f"{base_url}/api/v1/checkout",
                json={"shipping_address": "123 Research Lane, Bangalore", "payment_method": "credit_card"},
                headers=headers,
            )
            if checkout_r.status_code == 500:
                fail_outcome_a = TestExecutionOutcome.FAILED
            else:
                fail_outcome_a = TestExecutionOutcome.PASSED

        cov_resp = adapter.stop_coverage(session_id=sess_fail_a)
        raw_cov = cov_resp.get("data", {})
        exec_fail_a = collector.build_test_execution_coverage(
            execution_id="exec_demoshop_bug001_fail_cart_a",
            test_name="test_checkout_flat200_cart_a",
            outcome=fail_outcome_a,
            raw_coverage_data=raw_cov,
            test_type="synthesized_regression",
            source_revision="demo-shop-bug001",
            application_variant="buggy",
            environment_id="docker-8041",
            exit_code=1 if fail_outcome_a == TestExecutionOutcome.FAILED else 0,
        )
        executions.append(exec_fail_a)
        assert fail_outcome_a == TestExecutionOutcome.FAILED, "BUG-001 (Scenario A) did not trigger as expected!"

        # ----------------------------------------------------------------------
        # TEST 1B: FAILING TEST 2 - Checkout with FLAT200 Coupon (Cart B: Bob)
        # ----------------------------------------------------------------------
        await reset_db()
        sess_fail_b = "sess_fail_cart_b"
        adapter.start_coverage(session_id=sess_fail_b)

        fail_outcome_b = TestExecutionOutcome.FAILED
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Login Bob
            login_r = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "bob@example.com", "password": "BobPassword123!"},
            )
            token = login_r.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            # Add items: product_id 2 (250) and product_id 3 (500) -> subtotal 750
            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 2, "quantity": 1}, headers=headers)
            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 3, "quantity": 1}, headers=headers)

            # Apply FLAT200
            await client.post(f"{base_url}/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=headers)

            # Checkout -> Triggers BUG-001 (500 Internal Server Error)
            checkout_r = await client.post(
                f"{base_url}/api/v1/checkout",
                json={"shipping_address": "789 Industry Park, Hyderabad", "payment_method": "credit_card"},
                headers=headers,
            )
            if checkout_r.status_code == 500:
                fail_outcome_b = TestExecutionOutcome.FAILED
            else:
                fail_outcome_b = TestExecutionOutcome.PASSED

        cov_resp = adapter.stop_coverage(session_id=sess_fail_b)
        raw_cov = cov_resp.get("data", {})
        exec_fail_b = collector.build_test_execution_coverage(
            execution_id="exec_demoshop_bug001_fail_cart_b",
            test_name="test_checkout_flat200_cart_b",
            outcome=fail_outcome_b,
            raw_coverage_data=raw_cov,
            test_type="synthesized_regression",
            source_revision="demo-shop-bug001",
            application_variant="buggy",
            environment_id="docker-8041",
            exit_code=1 if fail_outcome_b == TestExecutionOutcome.FAILED else 0,
        )
        executions.append(exec_fail_b)
        assert fail_outcome_b == TestExecutionOutcome.FAILED, "BUG-001 (Scenario B) did not trigger as expected!"

        # ----------------------------------------------------------------------
        # TEST 2: PASSING TEST 1 - User Authentication
        # ----------------------------------------------------------------------
        await reset_db()
        sess_auth = "sess_pass_auth"
        adapter.start_coverage(session_id=sess_auth)
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            assert resp.status_code == 200

        cov_resp = adapter.stop_coverage(session_id=sess_auth)
        executions.append(
            collector.build_test_execution_coverage(
                execution_id="exec_pass_auth",
                test_name="test_auth_login",
                outcome=TestExecutionOutcome.PASSED,
                raw_coverage_data=cov_resp.get("data", {}),
                test_type="unit_auth",
                source_revision="demo-shop-bug001",
                application_variant="buggy",
            )
        )

        # ----------------------------------------------------------------------
        # TEST 3: PASSING TEST 2 - Product Catalog Browsing
        # ----------------------------------------------------------------------
        await reset_db()
        sess_cat = "sess_pass_cat"
        adapter.start_coverage(session_id=sess_cat)
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp1 = await client.get(f"{base_url}/api/v1/products")
            assert resp1.status_code == 200
            resp2 = await client.get(f"{base_url}/api/v1/products/1")
            assert resp2.status_code == 200

        cov_resp = adapter.stop_coverage(session_id=sess_cat)
        executions.append(
            collector.build_test_execution_coverage(
                execution_id="exec_pass_catalog",
                test_name="test_products_catalog",
                outcome=TestExecutionOutcome.PASSED,
                raw_coverage_data=cov_resp.get("data", {}),
                test_type="integration_catalog",
                source_revision="demo-shop-bug001",
                application_variant="buggy",
            )
        )

        # ----------------------------------------------------------------------
        # TEST 4: PASSING TEST 3 - Cart Management
        # ----------------------------------------------------------------------
        await reset_db()
        sess_cart = "sess_pass_cart"
        adapter.start_coverage(session_id=sess_cart)
        async with httpx.AsyncClient(timeout=10.0) as client:
            login_r = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            token = login_r.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            add_r = await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 1, "quantity": 1}, headers=headers)
            assert add_r.status_code == 200
            cart_r = await client.get(f"{base_url}/api/v1/cart", headers=headers)
            assert cart_r.status_code == 200

        cov_resp = adapter.stop_coverage(session_id=sess_cart)
        executions.append(
            collector.build_test_execution_coverage(
                execution_id="exec_pass_cart",
                test_name="test_cart_management",
                outcome=TestExecutionOutcome.PASSED,
                raw_coverage_data=cov_resp.get("data", {}),
                test_type="functional_cart",
                source_revision="demo-shop-bug001",
                application_variant="buggy",
            )
        )

        # ----------------------------------------------------------------------
        # TEST 5: PASSING TEST 4 - Checkout WITHOUT Coupon (Standard Clean Path)
        # ----------------------------------------------------------------------
        await reset_db()
        sess_nocoupon = "sess_pass_nocoupon"
        adapter.start_coverage(session_id=sess_nocoupon)
        async with httpx.AsyncClient(timeout=10.0) as client:
            login_r = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            token = login_r.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 1, "quantity": 1}, headers=headers)
            # Checkout without coupon succeeds 201 Created even on buggy build!
            checkout_r = await client.post(
                f"{base_url}/api/v1/checkout",
                json={"shipping_address": "456 Test Blvd, Pune", "payment_method": "credit_card"},
                headers=headers,
            )
            assert checkout_r.status_code == 201

        cov_resp = adapter.stop_coverage(session_id=sess_nocoupon)
        executions.append(
            collector.build_test_execution_coverage(
                execution_id="exec_pass_checkout_nocoupon",
                test_name="test_checkout_without_coupon",
                outcome=TestExecutionOutcome.PASSED,
                raw_coverage_data=cov_resp.get("data", {}),
                test_type="e2e_checkout_nocoupon",
                source_revision="demo-shop-bug001",
                application_variant="buggy",
            )
        )

        # ----------------------------------------------------------------------
        # TEST 6: PASSING TEST 5 - Checkout WITH Percentage Coupon (WELCOME10)
        # ----------------------------------------------------------------------
        await reset_db()
        sess_pct = "sess_pass_pct"
        adapter.start_coverage(session_id=sess_pct)
        async with httpx.AsyncClient(timeout=10.0) as client:
            login_r = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            token = login_r.json()["data"]["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            await client.post(f"{base_url}/api/v1/cart/items", json={"product_id": 1, "quantity": 1}, headers=headers)
            await client.post(f"{base_url}/api/v1/cart/apply-coupon", json={"code": "WELCOME10"}, headers=headers)
            # Percentage coupon checkout succeeds 201 Created even on buggy build!
            checkout_r = await client.post(
                f"{base_url}/api/v1/checkout",
                json={"shipping_address": "789 Test Road, Mumbai", "payment_method": "credit_card"},
                headers=headers,
            )
            assert checkout_r.status_code == 201

        cov_resp = adapter.stop_coverage(session_id=sess_pct)
        executions.append(
            collector.build_test_execution_coverage(
                execution_id="exec_pass_checkout_percent_coupon",
                test_name="test_checkout_percentage_coupon",
                outcome=TestExecutionOutcome.PASSED,
                raw_coverage_data=cov_resp.get("data", {}),
                test_type="e2e_checkout_percentage",
                source_revision="demo-shop-bug001",
                application_variant="buggy",
            )
        )

        # ----------------------------------------------------------------------
        # FAULT LOCALIZATION ANALYSIS
        # ----------------------------------------------------------------------
        service = FaultLocalizationService(
            artifact_store=store,
            source_roots=[Path(__file__).resolve().parent.parent.parent.parent],
        )

        # Ground truth root defect is specifically line 134 (discount arithmetic error)
        known_defect = {
            "file_path": "demo_shop/services/checkout_service.py",
            "lines": [134],
            "total_executable_statements": 53,  # Statements in demo_shop/services/
        }

        config = LocalizationConfiguration(
            include_source_context=True,
            context_window_size=5,
            max_rankings=30,
            min_ochiai_threshold=0.0,
            source_root_filter="demo_shop/services/",
            strict_single_revision=True,
        )

        # 1. Evaluate single-failure execution set to verify evidence calibration (MEDIUM grade)
        single_fail_executions = [exec_fail_a] + executions[2:]
        single_report = service.analyze_executions(
            executions=single_fail_executions,
            configuration=config,
            workflow_id="wf_demoshop_bug001_single",
            known_defect_info=known_defect,
        )
        assert single_report.evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.MEDIUM
        assert single_report.evidence_summary.quality_grade == EvidenceQualityGrade.MEDIUM, (
            "A single failing scenario must be graded MEDIUM under the calibrated rubric."
        )
        assert single_report.evidence_summary.distinct_failing_scenarios_count == 1
        assert single_report.evidence_summary.passing_executions_count == 5
        assert any("Single failure scenario observed" in r for r in single_report.evidence_summary.quality_reasons)

        # 2. Evaluate full benchmark execution set (2 distinct failing scenarios + 5 passing -> HIGH grade)
        report = service.analyze_executions(
            executions=executions,
            configuration=config,
            workflow_id="wf_demoshop_bug001",
            target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
            known_defect_info=known_defect,
        )

        # Verify Report Rigor - Dimension A: Spectrum Adequacy
        assert report is not None
        assert report.localization_id.startswith("loc_")
        assert report.evidence_summary.spectrum_adequacy == SpectrumAdequacyGrade.HIGH
        assert report.evidence_summary.quality_grade == EvidenceQualityGrade.HIGH
        assert report.evidence_summary.failing_executions_count == 2
        assert report.evidence_summary.distinct_failing_scenarios_count == 2
        assert report.evidence_summary.passing_executions_count == 5
        assert report.evidence_summary.distinct_passing_scenarios_count == 5
        assert report.evidence_summary.is_single_revision is True
        assert len(report.rankings) > 0

        # Verify Report Rigor - Dimension B: Localization Discrimination
        assert report.discrimination_summary is not None
        assert report.discrimination_summary.grade == LocalizationDiscriminationGrade.LIMITED
        assert report.discrimination_summary.highest_scoring_tie_group_size == 15
        assert report.discrimination_summary.highest_suspiciousness_score == 1.0
        assert report.discrimination_summary.is_defect_distinguishable is False

        # Ground truth evaluation checks (Tie-Aware)
        tie_eval = report.tie_aware_evaluation
        assert tie_eval is not None
        assert tie_eval["defect_file"] == "demo_shop/services/checkout_service.py"
        assert tie_eval["defect_lines"] == [134]
        assert tie_eval["is_tied"] is True, "Defect at 134 must be recognized as tied with basic-block statements"
        assert tie_eval["in_top_tie_group"] is True, "Defect belongs to highest Ochiai score group"
        assert tie_eval["tie_group_size"] == 15, f"Expected tied group of 15 statements, got {tie_eval['tie_group_size']}"
        assert tie_eval["rank_interval"] == [1, 15], f"Expected rank interval [1, 15], got {tie_eval['rank_interval']}"

        # Display Rank vs Algorithmic Discrimination
        assert tie_eval["deterministic_display_rank"] == 1
        assert tie_eval["deterministic_mrr"] == 1.0
        assert tie_eval["optimistic_top_1"] is True
        assert tie_eval["conservative_top_1"] is False, "Conservative Top-1 must be False because fault is tied"
        assert tie_eval["conservative_top_5"] is False, "Conservative Top-5 is False because tied group has 15 statements"
        assert tie_eval["expected_rank"] == 8.0, f"Expected rank should be (1+15)/2=8.0, got {tie_eval['expected_rank']}"
        assert tie_eval["expected_mrr"] == pytest.approx(0.2212, abs=1e-3)
        assert tie_eval["conservative_mrr"] == pytest.approx(0.0667, abs=1e-3)
        assert tie_eval["expected_exam_score"] == pytest.approx(15.0943, abs=1e-2)
        assert tie_eval["conservative_exam_score"] == pytest.approx(28.3019, abs=1e-2)

        # Expected Top-K Probabilities:
        # Top-1: 1/15 = 6.67%
        # Top-3: 3/15 = 20.00%
        # Top-5: 5/15 = 33.33%
        assert tie_eval["expected_top_1_prob"] == pytest.approx(0.0667, abs=1e-3)
        assert tie_eval["expected_top_3_prob"] == pytest.approx(0.2000, abs=1e-3)
        assert tie_eval["expected_top_5_prob"] == pytest.approx(0.3333, abs=1e-3)
        assert tie_eval["discrimination_grade"] == "LIMITED"
        assert tie_eval["highest_score_tie_group_size"] == 15
        assert tie_eval["is_defect_distinguishable"] is False

        top_loc = report.top_1_location
        assert top_loc is not None
        assert top_loc.file_path == "demo_shop/services/checkout_service.py"
        assert top_loc.line_number == 134
        assert top_loc.ochiai_score == 1.0
        assert top_loc.ef == 2
        assert top_loc.ep == 0

        # Persist benchmark records in isolated tmp_path output directory (never mutating shared storage/benchmarks)
        repo_root = Path(__file__).resolve().parent.parent.parent.parent
        shared_canonical_report = (
            repo_root / "storage" / "benchmarks" / "localization" / "loc_demoshop_bug001_report.json"
        )
        shared_before_bytes = (
            shared_canonical_report.read_bytes() if shared_canonical_report.exists() else None
        )

        bench_dir = tmp_path / "benchmarks" / "localization"
        bench_dir.mkdir(parents=True, exist_ok=True)

        report_file = bench_dir / "loc_demoshop_bug001_report.json"
        report_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        md_file = bench_dir / "loc_demoshop_bug001_report.md"
        md_content = FaultLocalizationReportGenerator.format_markdown(report)
        md_file.write_text(md_content, encoding="utf-8")

        metrics_file = bench_dir / "loc_demoshop_bug001_metrics.json"
        metrics_data = {
            "localization_id": report.localization_id,
            "spectrum_adequacy": report.evidence_summary.spectrum_adequacy.value,
            "evidence_quality": report.evidence_summary.quality_grade.value,
            "discrimination_grade": report.discrimination_summary.grade.value,
            "diversity_score": report.evidence_summary.diversity_score,
            "failing_executions": report.evidence_summary.failing_executions_count,
            "distinct_failing_scenarios": report.evidence_summary.distinct_failing_scenarios_count,
            "passing_executions": report.evidence_summary.passing_executions_count,
            "distinct_passing_scenarios": report.evidence_summary.distinct_passing_scenarios_count,
            "is_tied": tie_eval["is_tied"],
            "tie_group_size": tie_eval["tie_group_size"],
            "rank_interval": tie_eval["rank_interval"],
            "in_top_tie_group": tie_eval["in_top_tie_group"],
            "deterministic_display_rank": tie_eval["deterministic_display_rank"],
            "deterministic_mrr": tie_eval["deterministic_mrr"],
            "deterministic_exam_score": tie_eval["deterministic_exam_score"],
            "optimistic_top_1": tie_eval["optimistic_top_1"],
            "conservative_top_1": tie_eval["conservative_top_1"],
            "conservative_top_3": tie_eval["conservative_top_3"],
            "conservative_top_5": tie_eval["conservative_top_5"],
            "expected_top_1_prob": tie_eval["expected_top_1_prob"],
            "expected_top_3_prob": tie_eval["expected_top_3_prob"],
            "expected_top_5_prob": tie_eval["expected_top_5_prob"],
            "expected_rank": tie_eval["expected_rank"],
            "conservative_rank": tie_eval["conservative_rank"],
            "expected_mrr": tie_eval["expected_mrr"],
            "conservative_mrr": tie_eval["conservative_mrr"],
            "expected_exam_score": tie_eval["expected_exam_score"],
            "conservative_exam_score": tie_eval["conservative_exam_score"],
            "unique_suspiciousness_scores_count": tie_eval["unique_suspiciousness_scores_count"],
            "highest_score_tie_group_size": tie_eval["highest_score_tie_group_size"],
            "is_defect_distinguishable": tie_eval["is_defect_distinguishable"],
            "top_location": f"{top_loc.file_path}:{top_loc.line_number}",
            "top_score": top_loc.ochiai_score,
            "evaluation_denominator": tie_eval["total_executable_statements"],
        }
        metrics_file.write_text(json.dumps(metrics_data, indent=2), encoding="utf-8")

        assert report_file.exists() and report_file.parent == bench_dir
        assert md_file.exists() and len(md_content) > 0
        assert metrics_file.exists()
        if shared_before_bytes is not None:
            assert shared_canonical_report.read_bytes() == shared_before_bytes

        logger.info(
            "DemoShop Fault Localization Benchmark completed successfully: "
            "Display rank #%d, Expected rank #%.1f, Expected MRR=%.4f, Conservative Top-1=%s, Conservative Top-5=%s",
            tie_eval["deterministic_display_rank"],
            tie_eval["expected_rank"],
            tie_eval["expected_mrr"],
            tie_eval["conservative_top_1"],
            tie_eval["conservative_top_5"],
        )

    finally:
        # Tear down container safely
        if hasattr(env, "stop"):
            await env.stop()
        if hasattr(env, "cleanup"):
            await env.cleanup()
