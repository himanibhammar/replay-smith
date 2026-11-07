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
        # TEST 1: FAILING TEST - Checkout with FLAT200 Coupon (BUG-001 Trigger)
        # ----------------------------------------------------------------------
        await reset_db()
        adapter.start_coverage()

        fail_outcome = TestExecutionOutcome.FAILED
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Login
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
                fail_outcome = TestExecutionOutcome.FAILED
            else:
                fail_outcome = TestExecutionOutcome.PASSED

        cov_resp = adapter.stop_coverage()
        raw_cov = cov_resp.get("data", {})
        exec_fail = collector.build_test_execution_coverage(
            execution_id="exec_demoshop_bug001_fail",
            test_name="test_checkout_flat200_failing",
            outcome=fail_outcome,
            raw_coverage_data=raw_cov,
            test_type="synthesized_regression",
            source_revision="demo-shop-bug001",
            application_variant="buggy",
            environment_id="docker-8041",
            exit_code=1 if fail_outcome == TestExecutionOutcome.FAILED else 0,
        )
        executions.append(exec_fail)
        assert fail_outcome == TestExecutionOutcome.FAILED, "BUG-001 did not trigger as expected!"

        # ----------------------------------------------------------------------
        # TEST 2: PASSING TEST 1 - User Authentication
        # ----------------------------------------------------------------------
        await reset_db()
        adapter.start_coverage()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"{base_url}/api/v1/auth/login",
                json={"email": "alice@example.com", "password": "AlicePassword123!"},
            )
            assert resp.status_code == 200

        cov_resp = adapter.stop_coverage()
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
        adapter.start_coverage()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp1 = await client.get(f"{base_url}/api/v1/products")
            assert resp1.status_code == 200
            resp2 = await client.get(f"{base_url}/api/v1/products/1")
            assert resp2.status_code == 200

        cov_resp = adapter.stop_coverage()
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
        adapter.start_coverage()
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

        cov_resp = adapter.stop_coverage()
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
        adapter.start_coverage()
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

        cov_resp = adapter.stop_coverage()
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
        adapter.start_coverage()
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

        cov_resp = adapter.stop_coverage()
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

        known_defect = {
            "file_path": "demo_shop/services/checkout_service.py",
            "lines": list(range(128, 155)),
        }

        config = LocalizationConfiguration(
            include_source_context=True,
            context_window_size=5,
            max_rankings=30,
            min_ochiai_threshold=0.0,
            source_root_filter="demo_shop/services/",
            strict_single_revision=True,
        )

        report = service.analyze_executions(
            executions=executions,
            configuration=config,
            workflow_id="wf_demoshop_bug001",
            target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
            known_defect_info=known_defect,
        )

        # Verify Report Rigor
        assert report is not None
        assert report.localization_id.startswith("loc_")
        assert report.evidence_summary.quality_grade == EvidenceQualityGrade.HIGH
        assert report.evidence_summary.failing_executions_count == 1
        assert report.evidence_summary.passing_executions_count == 5
        assert report.evidence_summary.is_single_revision is True
        assert len(report.rankings) > 0

        # Ground truth evaluation checks
        defect_eval = report.known_defect_evaluation
        assert defect_eval is not None
        assert defect_eval["best_rank"] is not None
        assert defect_eval["best_rank"] == 1, f"Expected defect at Rank 1, found at #{defect_eval['best_rank']}"
        assert defect_eval["top_1_hit"] is True
        assert defect_eval["top_3_hit"] is True
        assert defect_eval["top_5_hit"] is True
        assert defect_eval["mrr"] == 1.0

        top_loc = report.top_1_location
        assert top_loc is not None
        assert top_loc.file_path == "demo_shop/services/checkout_service.py"
        assert 128 <= top_loc.line_number <= 154
        assert top_loc.ochiai_score == 1.0
        assert top_loc.ef == 1
        assert top_loc.ep == 0

        # Persist benchmark records to storage/benchmarks/localization
        repo_root = Path(__file__).resolve().parent.parent.parent.parent
        bench_dir = repo_root / "storage" / "benchmarks" / "localization"
        bench_dir.mkdir(parents=True, exist_ok=True)

        report_file = bench_dir / "loc_demoshop_bug001_report.json"
        report_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        md_file = bench_dir / "loc_demoshop_bug001_report.md"
        md_content = FaultLocalizationReportGenerator.format_markdown(report)
        md_file.write_text(md_content, encoding="utf-8")

        metrics_file = bench_dir / "loc_demoshop_bug001_metrics.json"
        metrics_data = {
            "localization_id": report.localization_id,
            "evidence_quality": report.evidence_summary.quality_grade.value,
            "diversity_score": report.evidence_summary.diversity_score,
            "failing_executions": report.evidence_summary.failing_executions_count,
            "passing_executions": report.evidence_summary.passing_executions_count,
            "top_1_hit": defect_eval["top_1_hit"],
            "top_3_hit": defect_eval["top_3_hit"],
            "top_5_hit": defect_eval["top_5_hit"],
            "best_rank": defect_eval["best_rank"],
            "mrr": defect_eval["mrr"],
            "top_location": f"{top_loc.file_path}:{top_loc.line_number}",
            "top_score": top_loc.ochiai_score,
        }
        metrics_file.write_text(json.dumps(metrics_data, indent=2), encoding="utf-8")

        logger.info("DemoShop Fault Localization Benchmark completed successfully: Top-1 hit at %s:%d (MRR=1.0)", top_loc.file_path, top_loc.line_number)

    finally:
        # Tear down container safely
        if hasattr(env, "stop"):
            await env.stop()
        if hasattr(env, "cleanup"):
            await env.cleanup()
