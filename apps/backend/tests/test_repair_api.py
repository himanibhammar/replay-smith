"""Integration tests for Automated Program Repair (APR) API endpoints."""

from datetime import datetime, timezone
import os
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import NormalizedRequest, RequestBody
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.main import app


@pytest.fixture
def test_workflow(tmp_path):
    store = WorkflowArtifactStore(base_dir=tmp_path)
    wf = NormalizedWorkflow(
        workflow_id="wf-repair-test-01",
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
                    body=RequestBody(json_payload={"coupon": "FLAT200"}),
                ),
            )
        ],
    )
    store.save(wf)
    return wf


@pytest.mark.asyncio
async def test_repair_api_lifecycle(test_workflow, tmp_path):
    app.state.settings.workflow_storage_dir = str(tmp_path)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Create repair request
        payload = {
            "workflow_id": test_workflow.workflow_id,
            "base_source_revision": "test-main",
            "repair_config": {
                "max_candidates": 2,
                "provider_name": "mock",
            },
        }
        res = await client.post("/api/v1/repairs", json=payload)
        assert res.status_code == 201
        data = res.json()["data"]
        repair_id = data["repair_id"]
        assert repair_id.startswith("repair-")

        # 2. Get repair request
        res = await client.get(f"/api/v1/repairs/{repair_id}")
        assert res.status_code == 200
        assert res.json()["data"]["workflow_id"] == test_workflow.workflow_id

        # 3. Generate candidates
        res = await client.post(
            f"/api/v1/repairs/{repair_id}/generate",
            json={"provider_name": "mock"},
        )
        assert res.status_code == 200
        candidates = res.json()["data"]
        assert len(candidates) >= 1
        cand_id = candidates[0]["candidate_id"]

        # 4. List candidates
        res = await client.get(f"/api/v1/repairs/{repair_id}/candidates")
        assert res.status_code == 200
        assert len(res.json()["data"]) >= 1

        # 5. Get candidate details
        res = await client.get(f"/api/v1/repairs/candidates/{cand_id}")
        assert res.status_code == 200
        assert res.json()["data"]["candidate_id"] == cand_id
        assert "unified_diff" in res.json()["data"]

        # 6. Get report (before validation)
        res = await client.get(f"/api/v1/repairs/{repair_id}/report")
        assert res.status_code == 200
        report = res.json()["data"]
        assert report["repair_id"] == repair_id
        assert "outcome" in report
        assert "research_metrics" in report


@pytest.mark.asyncio
async def test_repair_api_404_handling():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Missing repair
        res = await client.get("/api/v1/repairs/nonexistent-id")
        assert res.status_code == 404

        # Missing candidate
        res = await client.get("/api/v1/repairs/candidates/nonexistent-cand")
        assert res.status_code == 404

        # Missing validation
        res = await client.get("/api/v1/repairs/candidates/nonexistent-cand/validation")
        assert res.status_code == 404
