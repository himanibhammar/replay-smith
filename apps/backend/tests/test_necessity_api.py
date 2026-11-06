"""Integration tests for FastAPI necessity analysis endpoints."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
import pytest_asyncio
from httpx import AsyncClient

from replaysmith.engine.necessity.models.necessity import (
    ClassificationStatus,
    ConfidenceLevel,
    InteractionRole,
    NecessityClassification,
)
from replaysmith.engine.necessity.models.report import NecessityMapReport

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_nec_api_store")
    return async_client


@pytest.mark.asyncio
async def test_necessity_api_lifecycle(api_client_with_store: AsyncClient):
    """Test full necessity API endpoint lifecycle."""
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_bytes = har_path.read_bytes()

    # 1. Ingest workflow
    files = {"file": ("demoshop_coupon_benchmark.har", har_bytes, "application/json")}
    ingest_resp = await api_client_with_store.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_resp.status_code == 201
    wf_id = ingest_resp.json()["data"]["workflow_id"]

    mock_report = NecessityMapReport(
        analysis_id="nec-test-12345",
        workflow_id=wf_id,
        target_failure_hash="d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        total_interactions=2,
        total_experiments=3,
        classifications=[
            NecessityClassification(
                interaction_id="int-0",
                primary_role=InteractionRole.SETUP,
                confidence_score=0.92,
                confidence_level=ConfidenceLevel.HIGH,
                classification_status=ClassificationStatus.CONFIRMED,
                explanation="Prerequisite login",
            ),
            NecessityClassification(
                interaction_id="int-7",
                primary_role=InteractionRole.TRIGGER,
                confidence_score=0.90,
                confidence_level=ConfidenceLevel.HIGH,
                classification_status=ClassificationStatus.CONFIRMED,
                explanation="Coupon activation",
            ),
        ],
        role_distribution={"SETUP": 1, "TRIGGER": 1, "NOISE": 0, "SYMPTOM": 0, "UNCLEAR": 0},
        execution_time_seconds=2.5,
        summary_narrative="Target defect triggered by coupon calculation.",
    )

    # 2. Trigger Necessity Analysis (mocking run_analysis to avoid spinning up full live server in unit test)
    with patch(
        "replaysmith.engine.necessity.services.necessity_service.NecessityService.run_analysis",
        new_callable=AsyncMock,
        return_value=mock_report,
    ) as mock_run:
        nec_payload = {
            "target_failure_hash": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
            "candidate_interaction_ids": ["int-0", "int-7"],
            "authorized_target_origin": "http://localhost:8000",
            "enable_deletion": True,
            "enable_state_injection": True,
            "enable_trigger_isolation": True,
        }

        analyze_resp = await api_client_with_store.post(
            f"/api/v1/workflows/{wf_id}/necessity/analyze",
            json=nec_payload,
        )
        assert analyze_resp.status_code == 200
        data = analyze_resp.json()["data"]
        assert data["analysis_id"] == "nec-test-12345"
        assert data["workflow_id"] == wf_id
        assert len(data["classifications"]) == 2
        assert data["role_distribution"]["TRIGGER"] == 1
        mock_run.assert_awaited_once()

    # 3. Store mock report to disk so GET endpoints can find it
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore

    store = WorkflowArtifactStore(base_dir=Path(api_client_with_store._transport.app.state.settings.workflow_storage_dir))
    store.save_necessity_report(mock_report)

    # 4. Retrieve Report by ID
    get_report_resp = await api_client_with_store.get("/api/v1/necessity/nec-test-12345")
    assert get_report_resp.status_code == 200
    assert get_report_resp.json()["data"]["analysis_id"] == "nec-test-12345"

    # 5. Retrieve Report Summary
    summary_resp = await api_client_with_store.get("/api/v1/necessity/nec-test-12345/report")
    assert summary_resp.status_code == 200
    summary_data = summary_resp.json()["data"]
    assert summary_data["analysis_id"] == "nec-test-12345"
    assert "classifications" in summary_data

    # 6. List Necessity Reports for Workflow
    list_wf_resp = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/necessity")
    assert list_wf_resp.status_code == 200
    wf_reports = list_wf_resp.json()["data"]
    assert len(wf_reports) >= 1
    assert any(r["analysis_id"] == "nec-test-12345" for r in wf_reports)

    # 7. List All Necessity Reports
    list_all_resp = await api_client_with_store.get("/api/v1/necessity")
    assert list_all_resp.status_code == 200
    all_reports = list_all_resp.json()["data"]
    assert any(r["analysis_id"] == "nec-test-12345" for r in all_reports)

    # 8. Test 404 for unknown report
    not_found_resp = await api_client_with_store.get("/api/v1/necessity/nec-nonexistent")
    assert not_found_resp.status_code == 404


@pytest.mark.asyncio
async def test_necessity_persistence_reload_across_fresh_store(tmp_path: Path):
    """Verify complete necessity report and evidence reload cleanly from disk with fresh store instance."""
    from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
    from replaysmith.engine.necessity.models.evidence import EvidencePolarity, EvidenceRecord, EvidenceType
    from replaysmith.engine.necessity.models.experiment import (
        CounterfactualExperiment,
        ExperimentResultSummary,
        ExperimentType,
        ExperimentValidity,
    )

    store_dir = tmp_path / "persistence_store"
    store1 = WorkflowArtifactStore(base_dir=store_dir)

    exp = CounterfactualExperiment(
        experiment_id="exp-p-1",
        experiment_type=ExperimentType.SINGLE_DELETION,
        target_interaction_id="int-del",
        result=ExperimentResultSummary(
            experiment_id="exp-p-1",
            experiment_type=ExperimentType.SINGLE_DELETION,
            target_interaction_id="int-del",
            target_failure_reproduced=True,
            validity=ExperimentValidity.VALID,
        ),
    )

    ev = EvidenceRecord(
        interaction_id="int-del",
        experiment_id="exp-p-1",
        evidence_type=EvidenceType.DELETION_FAILURE_PRESERVED,
        target_role=InteractionRole.NOISE,
        polarity=EvidencePolarity.SUPPORTS,
        weight=0.90,
        description="Preserved H*",
    )

    classification = NecessityClassification(
        interaction_id="int-del",
        primary_role=InteractionRole.NOISE,
        confidence_score=0.95,
        confidence_level=ConfidenceLevel.HIGH,
        classification_status=ClassificationStatus.CONFIRMED,
        supporting_evidence=["Preserved H*"],
        experiment_ids=["exp-p-1"],
        unresolved_questions=[],
    )

    report = NecessityMapReport(
        analysis_id="nec-persist-test",
        workflow_id="wf-p-1",
        target_failure_hash="hash-123",
        total_interactions=1,
        total_experiments=1,
        classifications=[classification],
        role_distribution={"NOISE": 1},
        experiments=[exp],
        evidence_records=[ev],
        execution_time_seconds=1.23,
        summary_narrative="Persisted report summary.",
    )

    # Save via store1
    store1.save_necessity_report(report)

    # Reconstruct fresh store instance pointing to same directory
    store2 = WorkflowArtifactStore(base_dir=store_dir)
    loaded = store2.load_necessity_report("nec-persist-test")

    assert loaded is not None
    assert loaded.analysis_id == "nec-persist-test"
    assert loaded.workflow_id == "wf-p-1"
    assert len(loaded.classifications) == 1
    assert loaded.classifications[0].primary_role == InteractionRole.NOISE
    assert loaded.classifications[0].classification_status == ClassificationStatus.CONFIRMED
    assert len(loaded.experiments) == 1
    assert loaded.experiments[0].experiment_id == "exp-p-1"
    assert len(loaded.evidence_records) == 1
    assert loaded.evidence_records[0].evidence_type == EvidenceType.DELETION_FAILURE_PRESERVED

    # Listing through fresh store
    reports_for_wf = store2.list_necessity_reports(workflow_id="wf-p-1")
    assert len(reports_for_wf) == 1
    assert reports_for_wf[0]["analysis_id"] == "nec-persist-test"


@pytest.mark.asyncio
async def test_necessity_api_error_handling(api_client_with_store: AsyncClient):
    """Verify error handling on invalid workflow IDs and failed executions."""
    # 1. 404 for unknown workflow on analyze
    bad_wf_resp = await api_client_with_store.post(
        "/api/v1/workflows/nonexistent-wf-id/necessity/analyze",
        json={"target_failure_hash": "dummy"},
    )
    assert bad_wf_resp.status_code == 404

    # 2. 404 for unknown workflow on list
    bad_list_resp = await api_client_with_store.get(
        "/api/v1/workflows/nonexistent-wf-id/necessity"
    )
    assert bad_list_resp.status_code == 404

