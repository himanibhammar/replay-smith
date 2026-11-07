"""Unit tests for runtime coverage collector and normalizer."""

import pytest
from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
from replaysmith.engine.localization.models import (
    CoverageCollectionStatus,
    TestExecutionOutcome,
)


def test_coverage_collector_normalize_paths() -> None:
    collector = CoverageCollector()

    # Container Linux path
    p1 = "/app/src/demo_shop/services/checkout_service.py"
    assert collector.normalize_file_path(p1) == "demo_shop/services/checkout_service.py"

    # App relative path
    p2 = "/app/demo_shop/api/routes.py"
    assert collector.normalize_file_path(p2) == "demo_shop/api/routes.py"

    # Windows drive letter path
    p3 = "D:\\data\\vs code\\demo-shop\\src\\demo_shop\\models.py"
    assert collector.normalize_file_path(p3) == "demo_shop/models.py"


def test_coverage_collector_filter_third_party() -> None:
    collector = CoverageCollector()

    assert not collector.is_application_file("/app/.venv/lib/python3.11/site-packages/fastapi/routing.py")
    assert not collector.is_application_file("D:\\venv\\Lib\\site-packages\\pydantic\\main.py")
    assert not collector.is_application_file("<string>")
    assert collector.is_application_file("/app/src/demo_shop/services/cart_service.py")


def test_coverage_collector_process_raw_data() -> None:
    collector = CoverageCollector()

    raw_payload = {
        "files": {
            "/app/src/demo_shop/services/checkout_service.py": [10, 11, 12, 10, 15],
            "/app/src/demo_shop/models.py": {"executed_lines": [1, 2, 5], "missing_lines": [3, 4]},
            "/app/.venv/lib/site-packages/uvicorn/main.py": [100, 101],
        }
    }

    processed = collector.process_raw_coverage_data(raw_payload)

    assert "demo_shop/services/checkout_service.py" in processed
    cov1 = processed["demo_shop/services/checkout_service.py"]
    assert cov1.executed_lines == [10, 11, 12, 15]
    assert cov1.total_statements == 4

    assert "demo_shop/models.py" in processed
    cov2 = processed["demo_shop/models.py"]
    assert cov2.executed_lines == [1, 2, 5]
    assert cov2.missing_lines == [3, 4]
    assert cov2.total_statements == 5
    assert cov2.coverage_ratio == 0.6

    # site-packages must be excluded
    assert "uvicorn/main.py" not in processed


def test_coverage_collector_build_execution_coverage() -> None:
    collector = CoverageCollector()

    raw_cov = {
        "files": {
            "/app/src/demo_shop/services/checkout_service.py": [130, 131, 132],
        }
    }

    exec_cov = collector.build_test_execution_coverage(
        execution_id="exec_test_01",
        test_name="test_checkout_coupon",
        outcome=TestExecutionOutcome.FAILED,
        raw_coverage_data=raw_cov,
        source_revision="rev_abc123",
        application_variant="buggy",
        exit_code=1,
    )

    assert exec_cov.execution_id == "exec_test_01"
    assert exec_cov.outcome == TestExecutionOutcome.FAILED
    assert exec_cov.collection_status == CoverageCollectionStatus.SUCCESS
    assert exec_cov.total_executed_lines == 3
    assert "demo_shop/services/checkout_service.py" in exec_cov.files_coverage

