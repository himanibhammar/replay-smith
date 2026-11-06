"""Integration tests for FastAPI regression test synthesis endpoints."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
import pytest_asyncio
from httpx import AsyncClient

from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.synthesis.models.synthesis_report import (
    SynthesisConfiguration,
    SynthesisQualityMetrics,
    SynthesisReport,
)
from replaysmith.engine.synthesis.models.test_assertion import (
    AssertionProvenance,
    AssertionType,
    SynthesizedAssertion,
)
from replaysmith.engine.synthesis.models.test_case import SynthesizedTestCase
from replaysmith.engine.synthesis.models.test_step import SynthesizedTestStep
from replaysmith.engine.synthesis.models.verification import (
    BuggyFixedVerificationResult,
    SingleRunResult,
    VerificationOutcome,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_synth_api_store")
    return async_client


def _create_mock_synthesis_report(workflow_id: str, synthesis_id: str = "synth-test-12345") -> SynthesisReport:
    step = SynthesizedTestStep(
        step_index=0,
        interaction_id="int-0",
        interaction_role=None,
        http_method="POST",
        endpoint="/api/v1/auth/login",
        description="Authenticate user",
    )
    assertion = SynthesizedAssertion(
        assertion_id="asrt_0",
        target_step_index=0,
        assertion_type=AssertionType.HTTP_STATUS,
        provenance=AssertionProvenance.API_CONTRACT,
        expression="assert response.status_code == 200",
        expected_value=200,
        description="Verify status 200",
    )
    test_case = SynthesizedTestCase(
        test_id=f"test_{synthesis_id}",
        workflow_id=workflow_id,
        target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        name="test_checkout_coupon_invariant",
        description="Synthesized regression test",
        steps=[step],
        assertions=[assertion],
    )
    sample_code = (
        '"""Synthesized Regression Test"""\n'
        'import pytest\n'
        'import httpx\n\n'
        '@pytest.mark.asyncio\n'
        'async def test_checkout_coupon_invariant(api_client):\n'
        '    resp = await api_client.post("/api/v1/auth/login", json={})\n'
        '    assert resp.status_code == 200\n'
    )
    verification = BuggyFixedVerificationResult(
        verification_id="verif-12345",
        test_id=f"test_{synthesis_id}",
        outcome=VerificationOutcome.SUCCESS,
        is_discriminating=True,
        flakiness_score=0.0,
        buggy_runs=[
            SingleRunResult(run_id=f"buggy_{i}", variant="buggy", iteration=i, passed=False, exit_code=1, duration_seconds=0.2)
            for i in range(3)
        ],
        fixed_runs=[
            SingleRunResult(run_id=f"fixed_{i}", variant="fixed", iteration=i, passed=True, exit_code=0, duration_seconds=0.2)
            for i in range(3)
        ],
    )
    quality = SynthesisQualityMetrics(
        invariant_coverage_score=1.0,
        interaction_coverage_ratio=1.0,
        dynamic_rebinding_coverage=1.0,
        discriminating_power=True,
        flakiness_score=0.0,
        overall_quality="HIGH",
    )
    return SynthesisReport(
        synthesis_id=synthesis_id,
        workflow_id=workflow_id,
        target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        test_case=test_case,
        generated_code=sample_code,
        verification=verification,
        quality_metrics=quality,
        configuration=SynthesisConfiguration(),
        summary_narrative="Synthesized regression test successfully.",
    )


@pytest.mark.asyncio
async def test_synthesis_api_lifecycle(api_client_with_store: AsyncClient):
    """Test full synthesis API endpoint lifecycle: ingest, synthesize, get, report, code, list."""
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_bytes = har_path.read_bytes()

    # 1. Ingest workflow
    files = {"file": ("demoshop_coupon_benchmark.har", har_bytes, "application/json")}
    ingest_resp = await api_client_with_store.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_resp.status_code == 201
    wf_id = ingest_resp.json()["data"]["workflow_id"]

    mock_report = _create_mock_synthesis_report(workflow_id=wf_id, synthesis_id="synth-cycle-1")

    # 2. Trigger Synthesis via POST /workflows/{wf_id}/synthesize
    with patch(
        "replaysmith.engine.synthesis.services.synthesis_service.SynthesisService.synthesize_regression_test",
        new_callable=AsyncMock,
        return_value=mock_report,
    ) as mock_synth:
        synth_payload = {
            "target_failure_hash": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
            "candidate_interaction_ids": ["int-0"],
            "test_framework": "pytest",
            "output_async": True,
            "enable_verification": False,
        }

        resp = await api_client_with_store.post(
            f"/api/v1/workflows/{wf_id}/synthesize",
            json=synth_payload,
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["synthesis_id"] == "synth-cycle-1"
        assert data["workflow_id"] == wf_id
        assert len(data["test_case"]["steps"]) == 1
        assert data["quality_metrics"]["overall_quality"] == "HIGH"
        mock_synth.assert_awaited_once()

    # 3. Store report to disk to verify retrieval routes
    store = WorkflowArtifactStore(base_dir=Path(api_client_with_store._transport.app.state.settings.workflow_storage_dir))
    store.save_synthesis_report(mock_report)
    store.save_generated_test_file(wf_id, mock_report.synthesis_id, mock_report.generated_code)

    # 4. GET /synthesis/{synthesis_id}
    get_resp = await api_client_with_store.get(f"/api/v1/synthesis/{mock_report.synthesis_id}")
    assert get_resp.status_code == 200
    get_data = get_resp.json()["data"]
    assert get_data["synthesis_id"] == mock_report.synthesis_id
    assert get_data["test_case"]["name"] == "test_checkout_coupon_invariant"

    # 5. GET /synthesis/{synthesis_id}/report
    summary_resp = await api_client_with_store.get(f"/api/v1/synthesis/{mock_report.synthesis_id}/report")
    assert summary_resp.status_code == 200
    summary_data = summary_resp.json()["data"]
    assert summary_data["synthesis_id"] == mock_report.synthesis_id
    assert summary_data["verification_outcome"] == "SUCCESS"
    assert summary_data["overall_quality"] == "HIGH"
    assert summary_data["is_discriminating"] is True

    # 6. GET /synthesis/{synthesis_id}/code
    code_resp = await api_client_with_store.get(f"/api/v1/synthesis/{mock_report.synthesis_id}/code")
    assert code_resp.status_code == 200
    assert "assert resp.status_code == 200" in code_resp.text

    # 7. GET /synthesis (global list)
    list_resp = await api_client_with_store.get("/api/v1/synthesis")
    assert list_resp.status_code == 200
    items = list_resp.json()["data"]
    assert len(items) == 1
    assert items[0]["synthesis_id"] == mock_report.synthesis_id

    # 8. GET /workflows/{wf_id}/syntheses (workflow-scoped list)
    wf_list_resp = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/syntheses")
    assert wf_list_resp.status_code == 200
    wf_items = wf_list_resp.json()["data"]
    assert len(wf_items) == 1
    assert wf_items[0]["synthesis_id"] == mock_report.synthesis_id


@pytest.mark.asyncio
async def test_synthesis_api_404_handling(api_client_with_store: AsyncClient):
    """Test 404 responses for nonexistent synthesis artifacts and workflows."""
    resp = await api_client_with_store.get("/api/v1/synthesis/nonexistent-synth-id")
    assert resp.status_code == 404

    resp = await api_client_with_store.get("/api/v1/synthesis/nonexistent-synth-id/report")
    assert resp.status_code == 404

    resp = await api_client_with_store.get("/api/v1/synthesis/nonexistent-synth-id/code")
    assert resp.status_code == 404

    resp = await api_client_with_store.get("/api/v1/workflows/nonexistent-wf/syntheses")
    assert resp.status_code == 404

    synth_payload = {
        "target_failure_hash": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
    }
    resp = await api_client_with_store.post("/api/v1/workflows/nonexistent-wf/synthesize", json=synth_payload)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_synthesis_api_persistence_reload(api_client_with_store: AsyncClient):
    """Verify synthesis report artifact persistence and reload across clean store instance."""
    store_dir = Path(api_client_with_store._transport.app.state.settings.workflow_storage_dir)
    store = WorkflowArtifactStore(base_dir=store_dir)

    mock_report = _create_mock_synthesis_report(workflow_id="wf-reload-test", synthesis_id="synth-reload-001")
    path = store.save_synthesis_report(mock_report)
    assert path.exists()

    # Load via new store instance
    fresh_store = WorkflowArtifactStore(base_dir=store_dir)
    reloaded = fresh_store.load_synthesis_report("synth-reload-001")
    assert reloaded is not None
    assert reloaded.synthesis_id == "synth-reload-001"
    assert reloaded.target_failure_hash == mock_report.target_failure_hash
    assert len(reloaded.test_case.steps) == 1
    assert reloaded.quality_metrics.overall_quality == "HIGH"
    assert reloaded.verification is not None
    assert reloaded.verification.is_discriminating is True
