"""Integration tests for WorkflowValueAnalyzer service and FastAPI rebinding endpoints."""

from pathlib import Path
import tempfile
import pytest
import pytest_asyncio
from httpx import AsyncClient

from replaysmith.engine.ingestion.services.ingestion_service import WorkflowIngestionService
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.analysis.workflow_value_analyzer import WorkflowValueAnalyzer

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest_asyncio.fixture
async def api_client_with_store(async_client: AsyncClient, tmp_path: Path) -> AsyncClient:
    app = async_client._transport.app
    app.state.settings.workflow_storage_dir = str(tmp_path / "test_rebinding_store")
    return async_client


def test_analyzer_on_demoshop_motivating_har():
    har_path = FIXTURES_DIR / "demoshop_motivating.har"
    har_content = har_path.read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp_dir:
        store = WorkflowArtifactStore(base_dir=tmp_dir)
        ingest_service = WorkflowIngestionService(store=store)
        ingest_result = ingest_service.ingest_har(har_content, name="DemoShop Benchmark Motivating", persist=True)

        assert ingest_result.workflow is not None
        wf_id = ingest_result.workflow_id

        analyzer = WorkflowValueAnalyzer(artifact_store=store)
        graph, template = analyzer.analyze_by_id(wf_id, persist=True)

        # Value graph assertions
        assert graph.workflow_id == wf_id
        assert graph.schema_version == "1.0"
        assert len(graph.values) > 0
        assert len(graph.dependencies) > 0
        assert graph.statistics["total_dependencies"] > 0
        assert graph.statistics["confirmed_dependencies"] > 0

        # Verify artifacts were saved
        assert store.load_value_graph(wf_id) is not None
        assert store.load_template(wf_id) is not None

        # Template assertions
        assert template.workflow_id == wf_id
        assert template.total_placeholders > 0
        assert len(template.placeholder_mappings) > 0


@pytest.mark.asyncio
async def test_api_analyze_values_and_retrieve_endpoints(api_client_with_store: AsyncClient):
    har_path = FIXTURES_DIR / "demoshop_motivating.har"
    har_bytes = har_path.read_bytes()

    # 1. Ingest workflow
    files = {"file": ("demoshop_motivating.har", har_bytes, "application/json")}
    ingest_res = await api_client_with_store.post("/api/v1/workflows/ingest/har", files=files)
    assert ingest_res.status_code == 201
    wf_id = ingest_res.json()["data"]["workflow_id"]

    # 2. POST /api/v1/workflows/{id}/analyze/values
    analyze_res = await api_client_with_store.post(f"/api/v1/workflows/{wf_id}/analyze/values")
    assert analyze_res.status_code == 200
    analysis_payload = analyze_res.json()
    assert analysis_payload["status"] == "success"
    data = analysis_payload["data"]
    assert data["workflow_id"] == wf_id
    assert data["total_dependencies"] > 0
    assert data["confirmed_dependencies"] > 0
    assert data["total_placeholders"] > 0
    assert len(data["diagnostics"]) > 0

    # 3. GET /api/v1/workflows/{id}/value-graph
    graph_res = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/value-graph")
    assert graph_res.status_code == 200
    graph_payload = graph_res.json()
    assert graph_payload["status"] == "success"
    graph_data = graph_payload["data"]
    assert graph_data["workflow_id"] == wf_id
    assert len(graph_data["dependencies"]) > 0

    # 4. GET /api/v1/workflows/{id}/template
    tmpl_res = await api_client_with_store.get(f"/api/v1/workflows/{wf_id}/template")
    assert tmpl_res.status_code == 200
    tmpl_payload = tmpl_res.json()
    assert tmpl_payload["status"] == "success"
    tmpl_data = tmpl_payload["data"]
    assert tmpl_data["workflow_id"] == wf_id
    assert tmpl_data["total_placeholders"] > 0


@pytest.mark.asyncio
async def test_api_unknown_workflow_404(api_client_with_store: AsyncClient):
    # Non-existent workflow ID
    res = await api_client_with_store.post("/api/v1/workflows/non_existent_wf_999/analyze/values")
    assert res.status_code == 404
    assert "not found" in res.json()["message"].lower()

    res_graph = await api_client_with_store.get("/api/v1/workflows/non_existent_wf_999/value-graph")
    assert res_graph.status_code == 404

    res_tmpl = await api_client_with_store.get("/api/v1/workflows/non_existent_wf_999/template")
    assert res_tmpl.status_code == 404
