"""Integration tests for FastAPI workflow minimization endpoints."""

from pathlib import Path
import pytest
import pytest_asyncio
from httpx import AsyncClient

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_min_api_store")
    return async_client


@pytest.mark.asyncio
async def test_minimization_api_lifecycle(api_client_with_store: AsyncClient):
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_bytes = har_path.read_bytes()

    # 1. Ingest workflow
    files = {"file": ("demoshop_coupon_benchmark.har", har_bytes, "application/json")}
    ingest_resp = await api_client_with_store.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_resp.status_code == 201
    wf_id = ingest_resp.json()["data"]["workflow_id"]

    # 2. Trigger Minimization
    min_payload = {
        "authorized_target_origin": "http://localhost:8001",
        "target_failure_hash": "d5e46f99564ba92a5c9325a26c898e04fb060a68c4ec6fac9db21c1f661f9ab3",
        "algorithm": "replaydd",
        "initial_partitions": 2,
        "max_evaluations": 25,
        "max_duration_seconds": 120.0,
        "candidate_timeout_seconds": 15.0,
        "secret_bindings": {"password": "AlicePassword123!"},
        "verify_1_minimality": True,
    }

    min_resp = await api_client_with_store.post(
        f"/api/v1/workflows/{wf_id}/minimize",
        json=min_payload,
    )
    assert min_resp.status_code == 200
    report_data = min_resp.json()["data"]
    min_id = report_data["minimization_id"]

    assert report_data["workflow_id"] == wf_id
    assert report_data["algorithm"] == "replaydd"
    assert report_data["original_interaction_count"] == 9
    assert report_data["minimized_interaction_count"] < 9
    assert report_data["reduction_ratio"] > 0.0
    assert isinstance(report_data["is_1_minimal"], bool)

    # 3. Retrieve Minimization Report by ID
    get_report_resp = await api_client_with_store.get(f"/api/v1/minimizations/{min_id}")
    assert get_report_resp.status_code == 200
    assert get_report_resp.json()["data"]["minimization_id"] == min_id
    assert len(get_report_resp.json()["data"]["steps"]) > 0

    # 4. Retrieve Minimized Workflow Template
    get_wf_resp = await api_client_with_store.get(f"/api/v1/minimizations/{min_id}/workflow")
    assert get_wf_resp.status_code == 200
    template_data = get_wf_resp.json()["data"]
    assert len(template_data["interactions"]) == report_data["minimized_interaction_count"]

    # 5. List Minimizations for Workflow
    list_wf_min_resp = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/minimizations")
    assert list_wf_min_resp.status_code == 200
    min_list = list_wf_min_resp.json()["data"]
    assert len(min_list) >= 1
    assert any(m["minimization_id"] == min_id for m in min_list)

    # 6. List All Minimizations
    list_all_resp = await api_client_with_store.get("/api/v1/minimizations")
    assert list_all_resp.status_code == 200
    all_list = list_all_resp.json()["data"]
    assert any(m["minimization_id"] == min_id for m in all_list)

