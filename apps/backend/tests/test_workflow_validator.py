"""Comprehensive unit tests for workflow schema integrity and semantic validation."""

from datetime import datetime, timezone
from urllib.parse import urlparse
import pytest
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import ValidationStatus, WorkflowSourceType
from replaysmith.engine.ingestion.models.request import NormalizedRequest
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.validators.workflow_validator import WorkflowValidator


def _make_req(
    req_id: str,
    method: str = "GET",
    url: str = "https://example.com/api/v1/ping",
    seq_idx: int = 0,
    ts: datetime | None = None,
) -> NormalizedRequest:
    p = urlparse(url)
    return NormalizedRequest(
        request_id=req_id,
        sequence_index=seq_idx,
        method=method,
        original_url=url,
        normalized_url=url,
        url_scheme=p.scheme or "https",
        host=p.hostname or "example.com",
        port=p.port,
        path=p.path or "/",
        timestamp=ts or datetime.now(timezone.utc),
    )


def _make_valid_workflow() -> NormalizedWorkflow:
    t0 = datetime(2026, 11, 5, 12, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 5, 12, 0, 1, tzinfo=timezone.utc)
    i1 = NormalizedInteraction(
        interaction_id="inter-1",
        sequence_index=0,
        request=_make_req("r-1", "GET", "https://example.com/api/v1/ping", 0, t0),
        response=NormalizedResponse(status_code=200),
    )
    i2 = NormalizedInteraction(
        interaction_id="inter-2",
        sequence_index=1,
        request=_make_req("r-2", "POST", "https://example.com/api/v1/data", 1, t1),
        response=NormalizedResponse(status_code=201),
    )
    return NormalizedWorkflow(
        workflow_id="wf-valid-001",
        schema_version="1.0",
        source_type=WorkflowSourceType.HAR_UPLOAD,
        request_count=2,
        interactions=[i1, i2],
    )


def test_valid_workflow_passes() -> None:
    wf = _make_valid_workflow()
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is True
    assert report.status == ValidationStatus.VALID
    assert len(report.errors) == 0


def test_invalid_schema_version_fatal() -> None:
    wf = _make_valid_workflow()
    wf.schema_version = "99.0"
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert report.status == ValidationStatus.INVALID
    assert any("Unsupported schema_version '99.0'" in err for err in report.errors)


def test_empty_interactions_fatal() -> None:
    wf = _make_valid_workflow()
    wf.interactions = []
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert any("must contain at least one interaction" in err for err in report.errors)


def test_duplicate_interaction_ids_fatal() -> None:
    wf = _make_valid_workflow()
    wf.interactions[1].interaction_id = wf.interactions[0].interaction_id
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert any("duplicate interaction_id" in err.lower() for err in report.errors)


def test_non_sequential_sequence_numbers_fatal() -> None:
    wf = _make_valid_workflow()
    wf.interactions[1].sequence_index = 5  # should be 1
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert any("expected sequence_index 1" in err for err in report.errors)


def test_invalid_http_method_fatal() -> None:
    wf = _make_valid_workflow()
    wf.interactions[0].request.method = "INVALID_METHOD"
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert any("Invalid HTTP method" in err for err in report.errors)


def test_invalid_url_fatal() -> None:
    wf = _make_valid_workflow()
    wf.interactions[0].request.normalized_url = "not-a-valid-url"
    wf.interactions[0].request.url_scheme = ""
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is False
    assert any("Invalid request URL" in err for err in report.errors)


def test_non_chronological_timestamps_warning() -> None:
    wf = _make_valid_workflow()
    # interaction 1 started before interaction 0
    wf.interactions[0].request.timestamp = datetime(2026, 11, 5, 12, 0, 5, tzinfo=timezone.utc)
    wf.interactions[1].request.timestamp = datetime(2026, 11, 5, 12, 0, 1, tzinfo=timezone.utc)
    report = WorkflowValidator.validate(wf)
    # Warnings do not invalidate workflow
    assert report.is_valid is True
    assert report.status == ValidationStatus.WARNINGS
    assert any("timestamp" in w for w in report.warnings)


def test_missing_or_incomplete_response_warning() -> None:
    wf = _make_valid_workflow()
    wf.interactions[0].response = None
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is True
    assert report.status == ValidationStatus.WARNINGS
    assert any("has no response" in w for w in report.warnings)


def test_multiple_target_hosts_warning() -> None:
    wf = _make_valid_workflow()
    wf.interactions[1].request.host = "secondary-domain.org"
    wf.interactions[1].request.normalized_url = "https://secondary-domain.org/data"
    report = WorkflowValidator.validate(wf)
    assert report.is_valid is True
    assert report.status == ValidationStatus.WARNINGS
    assert any("spans multiple hosts" in w for w in report.warnings)
