"""Integration tests for FastAPI workflow ingestion, preview, inspection, and export endpoints."""

from pathlib import Path
from unittest.mock import patch
import pytest
import pytest_asyncio
from httpx import AsyncClient

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_storage")
    return async_client


@pytest.mark.asyncio
async def test_ingest_har_valid_file(api_client: AsyncClient) -> None:
    fixture_path = FIXTURES_DIR / "generic_rest.har"
    har_bytes = fixture_path.read_bytes()

    files = {"file": ("generic_rest.har", har_bytes, "application/json")}
    data = {"name": "Generic REST Test"}

    response = await api_client.post("/api/v1/workflows/ingest/har", files=files, data=data)
    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "success"
    res_data = payload["data"]
    assert res_data["name"] == "Generic REST Test"
    assert res_data["request_count"] == 5
    assert res_data["validation_status"] == "VALID"
    assert res_data["target_origin"] == "https://api.example.com"
    assert res_data["artifact_saved"] is True
    assert "X-Correlation-ID" in response.headers


@pytest.mark.asyncio
async def test_ingest_har_invalid_extension(api_client: AsyncClient) -> None:
    files = {"file": ("malicious.exe", b"binary-data", "application/octet-stream")}
    response = await api_client.post("/api/v1/workflows/ingest/har", files=files)
    assert response.status_code == 400
    payload = response.json()
    assert payload["status"] == "error"
    assert "Invalid file extension" in payload["message"]


@pytest.mark.asyncio
async def test_ingest_har_malformed_json(api_client: AsyncClient) -> None:
    files = {"file": ("broken.har", b"{not valid json...", "application/json")}
    response = await api_client.post("/api/v1/workflows/ingest/har", files=files)
    assert response.status_code == 400
    payload = response.json()
    assert payload["status"] == "error"
    assert "HAR parsing failed" in payload["message"]


@pytest.mark.asyncio
async def test_ingest_har_exceeds_size_limit(api_client: AsyncClient) -> None:
    app = api_client._transport.app
    original_size = app.state.settings.max_har_upload_size_mb
    app.state.settings.max_har_upload_size_mb = 1  # 1 MB limit

    try:
        # Create 1.5MB dummy content
        oversized = b"a" * (1024 * 1024 + 500000)
        files = {"file": ("huge.har", oversized, "application/json")}
        response = await api_client.post("/api/v1/workflows/ingest/har", files=files)
        assert response.status_code == 400
        payload = response.json()
        assert "exceeds maximum upload size" in payload["message"]
    finally:
        app.state.settings.max_har_upload_size_mb = original_size


@pytest.mark.asyncio
async def test_preview_workflow_endpoint(api_client: AsyncClient) -> None:
    import json
    fixture_path = FIXTURES_DIR / "dynamic_identifiers.har"
    har_dict = json.loads(fixture_path.read_text(encoding="utf-8"))

    response = await api_client.post("/api/v1/workflows/preview", json=har_dict)
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "success"
    data = payload["data"]
    assert data["schema_version"] == "1.0"
    stats = data["stats"]
    assert stats["total_requests"] == 3
    assert stats["methods"]["POST"] == 2
    assert stats["methods"]["GET"] == 1
    # Check that candidate dynamic dependencies were detected for order_id
    assert len(stats["dependency_candidates"]) > 0


@pytest.mark.asyncio
async def test_workflow_lifecycle_list_get_export(api_client: AsyncClient) -> None:
    fixture_path = FIXTURES_DIR / "redirect_chain.har"
    files = {"file": ("redirect_chain.har", fixture_path.read_bytes(), "application/json")}

    # 1. Ingest
    ingest_resp = await api_client.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_resp.status_code == 201
    wf_id = ingest_resp.json()["data"]["workflow_id"]

    # 2. List
    list_resp = await api_client.get("/api/v1/workflows")
    assert list_resp.status_code == 200
    descriptors = list_resp.json()["data"]
    assert any(d["workflow_id"] == wf_id for d in descriptors)

    # 3. Get single
    get_resp = await api_client.get(f"/api/v1/workflows/{wf_id}")
    assert get_resp.status_code == 200
    wf_data = get_resp.json()["data"]
    assert wf_data["workflow_id"] == wf_id
    assert wf_data["request_count"] == 3

    # 4. Export
    export_resp = await api_client.get(f"/api/v1/workflows/{wf_id}/export")
    assert export_resp.status_code == 200
    assert "attachment" in export_resp.headers["Content-Disposition"]
    assert wf_id in export_resp.text


@pytest.mark.asyncio
async def test_get_workflow_not_found(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/workflows/non-existent-wf-12345")
    assert response.status_code == 404
    payload = response.json()
    assert payload["status"] == "error"
    assert "NOT_FOUND" in payload["error_code"]


@pytest.mark.asyncio
async def test_demoshop_motivating_e2e_ingestion(api_client: AsyncClient) -> None:
    fixture_path = FIXTURES_DIR / "demoshop_motivating.har"
    files = {"file": ("demoshop_motivating.har", fixture_path.read_bytes(), "application/json")}

    response = await api_client.post("/api/v1/workflows/ingest/har", files=files)
    assert response.status_code == 201
    payload = response.json()
    wf_id = payload["data"]["workflow_id"]

    # Retrieve stored artifact
    get_resp = await api_client.get(f"/api/v1/workflows/{wf_id}")
    assert get_resp.status_code == 200
    workflow = get_resp.json()["data"]

    # Verify 10 interactions
    assert workflow["request_count"] == 10
    assert len(workflow["interactions"]) == 10

    # Verify sensitive password and token are redacted
    import json
    workflow_str = json.dumps(workflow)
    assert "BenchPass123!" not in workflow_str
    assert "demo_jwt_token_alice_123" not in workflow_str
    assert "PSEUDO_PASSWORD_" in workflow_str
    assert "PSEUDO_AUTHORIZATION_HEADER_" in workflow_str


@pytest.mark.asyncio
async def test_no_outbound_network_requests_during_ingestion(api_client: AsyncClient) -> None:
    """Security property: Ingestion is strictly an offline parse & transform operation."""
    fixture_path = FIXTURES_DIR / "generic_rest.har"
    files = {"file": ("generic_rest.har", fixture_path.read_bytes(), "application/json")}

    with patch("http.client.HTTPConnection.connect") as mock_connect, patch("urllib.request.urlopen") as mock_urlopen:
        response = await api_client.post("/api/v1/workflows/ingest/har", files=files)
        assert response.status_code == 201
        assert mock_connect.call_count == 0
        assert mock_urlopen.call_count == 0
