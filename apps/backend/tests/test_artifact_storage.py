"""Comprehensive unit tests for workflow artifact storage and path traversal defense."""

from datetime import datetime, timezone
from pathlib import Path
import tempfile
from typing import Generator
import pytest
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import WorkflowSourceType
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore


@pytest.fixture
def temp_store() -> Generator[WorkflowArtifactStore, None, None]:
    with tempfile.TemporaryDirectory() as tmp_dir:
        yield WorkflowArtifactStore(base_dir=tmp_dir)


def _make_dummy_workflow(wf_id: str = "wf-store-test-01") -> NormalizedWorkflow:
    inter = NormalizedInteraction(
        interaction_id="inter-1",
        sequence_index=0,
        request=NormalizedRequest(
            request_id="r-1",
            sequence_index=0,
            method="GET",
            original_url="https://example.com/api",
            normalized_url="https://example.com/api",
            url_scheme="https",
            host="example.com",
            path="/api",
            timestamp=datetime.now(timezone.utc),
        ),
        response=NormalizedResponse(status_code=200),
    )
    return NormalizedWorkflow(
        workflow_id=wf_id,
        schema_version="1.0",
        source_type=WorkflowSourceType.HAR_UPLOAD,
        request_count=1,
        interactions=[inter],
        name="Test Workflow",
    )


def test_save_and_load_workflow(temp_store: WorkflowArtifactStore) -> None:
    wf = _make_dummy_workflow("wf-alpha")
    path = temp_store.save(wf)
    assert path.exists()
    assert path.name == "wf-alpha.json"

    loaded = temp_store.load("wf-alpha")
    assert loaded.workflow_id == "wf-alpha"
    assert loaded.request_count == 1
    assert loaded.interactions[0].request.normalized_url == "https://example.com/api"


def test_list_workflows(temp_store: WorkflowArtifactStore) -> None:
    wf1 = _make_dummy_workflow("wf-01")
    wf2 = _make_dummy_workflow("wf-02")
    temp_store.save(wf1)
    temp_store.save(wf2)

    descriptors = temp_store.list_workflows()
    ids = [d["workflow_id"] for d in descriptors]
    assert "wf-01" in ids
    assert "wf-02" in ids


def test_load_non_existent_raises_file_not_found(temp_store: WorkflowArtifactStore) -> None:
    with pytest.raises(FileNotFoundError):
        temp_store.load("non-existent-wf")


def test_export_json_valid_string(temp_store: WorkflowArtifactStore) -> None:
    wf = _make_dummy_workflow("wf-export")
    temp_store.save(wf)
    exported = temp_store.export_json("wf-export")
    assert isinstance(exported, str)
    assert '"workflow_id": "wf-export"' in exported


def test_path_traversal_defense_rejected(temp_store: WorkflowArtifactStore) -> None:
    traversal_ids = [
        "../../etc/passwd",
        "..\\..\\windows\\system32",
        "foo/bar",
        "foo\\bar",
        "wf;rm -rf /",
        "wf with spaces",
    ]
    for tid in traversal_ids:
        with pytest.raises(ValueError):
            temp_store.load(tid)


def test_atomic_write_safety(temp_store: WorkflowArtifactStore) -> None:
    wf = _make_dummy_workflow("wf-atomic")
    path = temp_store.save(wf)
    # Ensure no lingering .tmp files exist
    tmp_files = list(temp_store.base_dir.glob("*.tmp"))
    assert len(tmp_files) == 0
    assert path.exists()
