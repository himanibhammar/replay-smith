"""Integration tests for FastAPI replay orchestration endpoints."""

from pathlib import Path
import pytest
import pytest_asyncio
from httpx import AsyncClient

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_replay_api_store")
    return async_client


@pytest.mark.asyncio
async def test_replay_api_e2e_lifecycle(api_client_with_store: AsyncClient):
    har_path = FIXTURES_DIR / "demoshop_coupon_benchmark.har"
    har_bytes = har_path.read_bytes()

    # 1. Ingest workflow
    files = {"file": ("demoshop_coupon_benchmark.har", har_bytes, "application/json")}
    ingest_resp = await api_client_with_store.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_resp.status_code == 201
    wf_id = ingest_resp.json()["data"]["workflow_id"]

    # 2. Trigger Replay (Buggy Mode)
    replay_payload = {
        "authorized_target_origin": "http://localhost:8001",
        "secret_bindings": {"password": "AlicePassword123!"},
        "bug_mode": True,
    }
    replay_resp = await api_client_with_store.post(
        f"/api/v1/workflows/{wf_id}/replay",
        json=replay_payload,
    )
    assert replay_resp.status_code == 200
    report_data = replay_resp.json()["data"]
    replay_id = report_data["replay_id"]
    assert report_data["workflow_id"] == wf_id
    assert report_data["reproduction_assessment"] == "REPRODUCED"
    assert report_data["observed_failure"] is not None
    assert report_data["observed_failure"]["failure_category"] == "BUSINESS_INVARIANT"
    assert report_data["observed_failure"]["http_status"] == 500

    # 3. Retrieve Replay Report by ID
    get_report_resp = await api_client_with_store.get(f"/api/v1/replays/{replay_id}")
    assert get_report_resp.status_code == 200
    assert get_report_resp.json()["data"]["replay_id"] == replay_id
    assert get_report_resp.json()["data"]["observed_failure"]["fingerprint"] is not None

    # 4. List Replay Reports for Workflow
    list_resp = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/replays")
    assert list_resp.status_code == 200
    replays_list = list_resp.json()["data"]
    assert len(replays_list) >= 1
    assert any(r["replay_id"] == replay_id for r in replays_list)

    # 5. Verify Defect Reproduction (1 repetition for fast API test)
    verify_payload = {
        "authorized_target_origin": "http://localhost:8001",
        "secret_bindings": {"password": "AlicePassword123!"},
        "repetitions": 1,
    }
    verif_resp = await api_client_with_store.post(
        f"/api/v1/workflows/{wf_id}/verify-reproduction",
        json=verify_payload,
    )
    assert verif_resp.status_code == 200
    verif_data = verif_resp.json()["data"]
    assert verif_data["verification_status"] == "REPRODUCED"
    assert verif_data["is_deterministic"] is True
    assert verif_data["total_buggy_runs"] == 1
    assert verif_data["total_fixed_runs"] == 1


@pytest.mark.asyncio
async def test_replay_api_not_found_handling(api_client_with_store: AsyncClient):
    # Unknown replay ID
    resp = await api_client_with_store.get("/api/v1/replays/nonexistent-replay-uuid")
    assert resp.status_code == 404

    # Unknown workflow ID for replay
    replay_payload = {
        "authorized_target_origin": "http://localhost:8001",
        "bug_mode": False,
    }
    resp = await api_client_with_store.post(
        "/api/v1/workflows/nonexistent-wf-uuid/replay",
        json=replay_payload,
    )
    assert resp.status_code == 404

    # Unknown workflow ID for replays list
    resp = await api_client_with_store.get("/api/v1/workflows/nonexistent-wf-uuid/replays")
    assert resp.status_code == 404
