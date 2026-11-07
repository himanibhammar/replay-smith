"""Integration tests for FastAPI Fault Localization endpoints."""

from pathlib import Path
import pytest
import pytest_asyncio
from httpx import AsyncClient

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.localization.models import (
    FileCoverageData,
    TestExecutionCoverage,
    TestExecutionOutcome,
)


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_loc_api_store")
    return async_client


def _sample_executions() -> list[dict]:
    failing = TestExecutionCoverage(
        execution_id="exec_api_fail_1",
        test_name="test_checkout_flat200",
        outcome=TestExecutionOutcome.FAILED,
        source_revision="rev_test_01",
        files_coverage={
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[128, 129, 130, 135],
                total_statements=10,
            )
        },
    ).model_dump(mode="json")

    passing_1 = TestExecutionCoverage(
        execution_id="exec_api_pass_1",
        test_name="test_login",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="rev_test_01",
        files_coverage={
            "demo_shop/services/auth_service.py": FileCoverageData(
                file_path="demo_shop/services/auth_service.py",
                executed_lines=[20, 21, 22],
                total_statements=5,
            )
        },
    ).model_dump(mode="json")

    passing_2 = TestExecutionCoverage(
        execution_id="exec_api_pass_2",
        test_name="test_checkout_no_coupon",
        outcome=TestExecutionOutcome.PASSED,
        source_revision="rev_test_01",
        files_coverage={
            "demo_shop/services/checkout_service.py": FileCoverageData(
                file_path="demo_shop/services/checkout_service.py",
                executed_lines=[128, 129, 130, 160],
                total_statements=10,
            )
        },
    ).model_dump(mode="json")

    return [failing, passing_1, passing_2]


@pytest.mark.asyncio
async def test_localization_lifecycle_api(api_client_with_store: AsyncClient) -> None:
    client = api_client_with_store
    wf_id = "wf_api_test_01"

    # 1. Analyze fault endpoint
    payload = {
        "executions": _sample_executions(),
        "configuration": {
            "include_source_context": False,
            "max_rankings": 10,
            "min_ochiai_threshold": 0.0,
        },
        "target_failure_hash": "hash_sample_01",
        "known_defect_info": {
            "file_path": "demo_shop/services/checkout_service.py",
            "lines": [135],
        },
    }

    resp = await client.post(f"/api/v1/localization/{wf_id}/analyze", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    report_data = data["data"]
    loc_id = report_data["localization_id"]
    assert loc_id.startswith("loc_")
    assert report_data["workflow_id"] == wf_id
    assert len(report_data["rankings"]) > 0

    # Line 135 was only covered by failing execution -> top ranked
    top = report_data["rankings"][0]
    assert top["line_number"] == 135
    assert top["ochiai_score"] == 1.0

    # 2. Get full report
    resp_get = await client.get(f"/api/v1/localization/{loc_id}")
    assert resp_get.status_code == 200
    assert resp_get.json()["data"]["localization_id"] == loc_id

    # 3. Get markdown report
    resp_md = await client.get(f"/api/v1/localization/{loc_id}/report")
    assert resp_md.status_code == 200
    md_data = resp_md.json()["data"]
    assert "Suspicious Locations Ranking" in md_data["markdown"]
    assert md_data["quality_grade"] in ("HIGH", "MEDIUM", "LOW", "INSUFFICIENT")

    # 4. Get rankings
    resp_rank = await client.get(f"/api/v1/localization/{loc_id}/rankings")
    assert resp_rank.status_code == 200
    rankings = resp_rank.json()["data"]
    assert len(rankings) > 0
    assert rankings[0]["rank"] == 1

    # 5. Get executions summary
    resp_exec = await client.get(f"/api/v1/localization/{loc_id}/executions")
    assert resp_exec.status_code == 200
    exec_data = resp_exec.json()["data"]
    assert exec_data["failing_executions_count"] == 1
    assert exec_data["passing_executions_count"] == 2

    # 6. List reports
    resp_list = await client.get("/api/v1/localization")
    assert resp_list.status_code == 200
    summaries = resp_list.json()["data"]
    assert len(summaries) >= 1
    assert any(s["localization_id"] == loc_id for s in summaries)

    # 7. 404 for non-existent report
    resp_404 = await client.get("/api/v1/localization/loc_nonexistent_xyz")
    assert resp_404.status_code == 404

