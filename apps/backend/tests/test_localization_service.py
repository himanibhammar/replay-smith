"""Unit and integration tests for FaultLocalizationService."""

import tempfile
from pathlib import Path
import pytest

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.models import (
    EvidenceQualityGrade,
    FileCoverageData,
    LocalizationConfiguration,
    TestExecutionCoverage,
    TestExecutionOutcome,
)
from replaysmith.engine.localization.service.localization_service import (
    FaultLocalizationService,
)


def _build_test_executions() -> list[TestExecutionCoverage]:
    """Create a synthetic suite with 1 failing execution and 4 passing executions."""
    # Buggy statement is line 135 in checkout_service.py
    # Failing execution covers lines 100, 110, 120, 135, 140
    # Passing 1 (catalog) covers lines 10, 11
    # Passing 2 (cart) covers lines 50, 51, 100
    # Passing 3 (checkout without coupon) covers lines 100, 110, 120, 160 (does NOT cover 135)
    # Passing 4 (checkout percentage coupon) covers lines 100, 110, 120, 130 (does NOT cover 135)

    failing = TestExecutionCoverage(
        execution_id="exec_fail_01",
        test_name="test_checkout_flat_coupon_failing",
        outcome=TestExecutionOutcome.FAILED,
        source_revision="git_rev_001",
        application_variant="buggy",
        files_coverage={
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[100, 110, 120, 135, 140],
                total_statements=10,
            ),
        },
    )

    pass1 = TestExecutionCoverage(
        execution_id="exec_pass_01",
        test_name="test_products_catalog",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="git_rev_001",
        files_coverage={
            "demo_shop/services/product_service.py": FileCoverageData(
                file_path="demo_shop/services/product_service.py",
                executed_lines=[10, 11],
                total_statements=5,
            ),
        },
    )

    pass2 = TestExecutionCoverage(
        execution_id="exec_pass_02",
        test_name="test_add_cart_item",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="git_rev_001",
        files_coverage={
            "demo_shop/services/cart_service.py": FileCoverageData(
                file_path="demo_shop/services/cart_service.py",
                executed_lines=[50, 51],
                total_statements=5,
            ),
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[100],
                total_statements=10,
            ),
        },
    )

    pass3 = TestExecutionCoverage(
        execution_id="exec_pass_03",
        test_name="test_checkout_standard",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="git_rev_001",
        files_coverage={
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[100, 110, 120, 160],
                total_statements=10,
            ),
        },
    )

    pass4 = TestExecutionCoverage(
        execution_id="exec_pass_04",
        test_name="test_checkout_percent_coupon",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="git_rev_001",
        files_coverage={
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[100, 110, 120, 130],
                total_statements=10,
            ),
        },
    )

    return [failing, pass1, pass2, pass3, pass4]


def test_localization_service_analyze_and_rank() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        store = WorkflowArtifactStore(base_dir=tmp_dir)
        service = FaultLocalizationService(artifact_store=store)

        executions = _build_test_executions()
        config = LocalizationConfiguration(
            include_source_context=False,
            min_ochiai_threshold=0.0,
            max_rankings=20,
        )

        known_defect = {
            "file_path": "demo_shop/services/checkout_service.py",
            "lines": [135, 140],
        }

        report = service.analyze_executions(
            executions=executions,
            configuration=config,
            workflow_id="wf_bench_01",
            target_failure_hash="hash_bug_001",
            known_defect_info=known_defect,
        )

        # Basic validations
        assert report.localization_id.startswith("loc_")
        assert report.workflow_id == "wf_bench_01"
        assert report.target_failure_hash == "hash_bug_001"
        assert report.evidence_summary.quality_grade == EvidenceQualityGrade.MEDIUM
        assert report.evidence_summary.distinct_failing_scenarios_count == 1
        assert report.evidence_summary.failing_executions_count == 1
        assert report.evidence_summary.passing_executions_count == 4

        # Rank 1 statement must be line 135 or 140 (ef=1, ep=0 -> Ochiai = 1.0)
        assert len(report.rankings) > 0
        top = report.rankings[0]
        assert top.ochiai_score == 1.0
        assert top.ef == 1
        assert top.ep == 0
        assert top.file_path == "demo_shop/services/checkout_service.py"
        assert top.line_number in [135, 140]

        # Ground truth evaluation
        assert report.known_defect_evaluation is not None
        assert report.known_defect_evaluation["top_1_hit"] is True
        assert report.known_defect_evaluation["top_3_hit"] is True
        assert report.known_defect_evaluation["top_5_hit"] is True
        assert report.known_defect_evaluation["best_rank"] == 1
        assert report.known_defect_evaluation["mrr"] == 1.0

        # Artifact persistence check
        loaded_report = service.get_report(report.localization_id)
        assert loaded_report is not None
        assert loaded_report.localization_id == report.localization_id
        assert len(loaded_report.rankings) == len(report.rankings)

        # Descriptor list check
        summaries = service.list_reports(workflow_id="wf_bench_01")
        assert len(summaries) == 1
        assert summaries[0]["localization_id"] == report.localization_id

