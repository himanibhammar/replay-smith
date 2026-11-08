"""Integration tests for repair experiments and provider readiness API endpoints."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
import pytest

from replaysmith.main import app
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.repair.models import RepairConfiguration, RepairRequest


@pytest.fixture
def test_client(tmp_path: Path):
    from datetime import datetime, timezone
    from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
    from replaysmith.engine.ingestion.models.request import NormalizedRequest
    from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow

    app.state.settings = type("MockSettings", (), {
        "workflow_storage_dir": str(tmp_path / "artifacts"),
    })()
    store = WorkflowArtifactStore(base_dir=tmp_path / "artifacts")

    wf = NormalizedWorkflow(
        workflow_id="wf_api_test",
        interactions=[
            NormalizedInteraction(
                interaction_id="inter-1",
                sequence_index=0,
                request=NormalizedRequest(
                    request_id="r-1",
                    sequence_index=0,
                    method="POST",
                    original_url="http://localhost:8000/api/v1/checkout",
                    normalized_url="http://localhost:8000/api/v1/checkout",
                    url_scheme="http",
                    host="localhost",
                    path="/api/v1/checkout",
                    timestamp=datetime.now(timezone.utc),
                ),
            )
        ],
    )
    store.save(wf)

    req = RepairRequest(
        workflow_id="wf_api_test",
        repository_path="demo-shop",
        base_source_revision="main",
    )
    store.save_repair_request(req)
    return TestClient(app), req.repair_id


def test_api_list_providers(test_client):
    client, _ = test_client
    resp = client.get("/api/v1/repairs/providers")
    assert resp.status_code == 200
    data = resp.json()["data"]
    names = [p["provider_name"] for p in data]
    assert "gemini" in names
    assert "qwen" in names
    assert "mock" in names


def test_api_check_providers_health(test_client):
    client, _ = test_client
    resp = client.get("/api/v1/repairs/providers/health")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "gemini" in data
    assert "qwen" in data
    assert "mock" in data
    assert data["mock"]["status"] == "READY"


def test_api_list_experiment_configurations(test_client):
    client, _ = test_client
    resp = client.get("/api/v1/repairs/experiments/configurations")
    assert resp.status_code == 200
    data = resp.json()["data"]
    configs = [c["configuration"] for c in data]
    assert "E1_ONE_SHOT" in configs
    assert "E2_REPOSITORY_AWARE" in configs
    assert "E3_ITERATIVE_EVIDENCE" in configs
    assert "E4_FULL_METHODOLOGY" in configs


def test_api_launch_and_retrieve_experiment(test_client):
    client, repair_id = test_client
    payload = {
        "repair_id": repair_id,
        "experiment_type": "E1_ONE_SHOT",
        "provider_name": "mock",
        "max_iterations": 2,
        "token_budget": 2000,
    }
    resp = client.post("/api/v1/repairs/experiments", json=payload)
    assert resp.status_code == 201
    exp_data = resp.json()["data"]
    exp_id = exp_data["experiment_id"]
    assert exp_data["experiment_type"] == "E1_ONE_SHOT"
    assert exp_data["provider_name"] == "mock"

    # GET experiment manifest
    get_resp = client.get(f"/api/v1/repairs/experiments/{exp_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["data"]["experiment_id"] == exp_id

    # GET experiment report
    report_resp = client.get(f"/api/v1/repairs/experiments/{exp_id}/report")
    assert report_resp.status_code == 200
    report_data = report_resp.json()["data"]
    assert report_data["experiment_id"] == exp_id
    assert "research_metrics" in report_data

