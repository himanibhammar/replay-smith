"""Comprehensive unit tests for HTTP request and workflow normalization."""

from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlparse
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import WorkflowSourceType
from replaysmith.engine.ingestion.models.request import HeaderItem, NormalizedRequest, QueryParamItem
from replaysmith.engine.ingestion.models.response import NormalizedResponse
from replaysmith.engine.ingestion.models.workflow import CURRENT_WORKFLOW_SCHEMA_VERSION
from replaysmith.engine.ingestion.normalizers.request_normalizer import RequestNormalizer
from replaysmith.engine.ingestion.normalizers.response_normalizer import ResponseNormalizer
from replaysmith.engine.ingestion.normalizers.workflow_normalizer import WorkflowNormalizer


def _make_req(
    method: str = "GET",
    url: str = "https://example.com/api/test",
    headers: Optional[List[HeaderItem]] = None,
    query_params: Optional[List[QueryParamItem]] = None,
) -> NormalizedRequest:
    p = urlparse(url)
    return NormalizedRequest(
        request_id="req-1",
        sequence_index=0,
        method=method,
        original_url=url,
        normalized_url=url,
        url_scheme=p.scheme or "https",
        host=p.hostname or "example.com",
        port=p.port,
        path=p.path or "/",
        headers=headers or [],
        query_params=query_params or [],
        timestamp=datetime.now(timezone.utc),
    )


def test_request_method_normalization() -> None:
    req = _make_req(method="post")
    normalized = RequestNormalizer.normalize(req)
    assert normalized.method == "POST"


def test_url_normalization_scheme_path_fragment() -> None:
    req = _make_req(
        method="GET",
        url="HTTP://EXAMPLE.COM:80/path/to/resource/#section-one",
    )
    normalized = RequestNormalizer.normalize(req)
    # Default port 80 for HTTP is removed, scheme and host lowercased, fragment stripped
    assert normalized.normalized_url == "http://example.com/path/to/resource/"
    assert normalized.host == "example.com"
    assert normalized.port is None or normalized.port == 80


def test_header_normalization_and_whitespace_trimming() -> None:
    headers = [
        HeaderItem(name=" Content-Type ", value=" application/json "),
        HeaderItem(name="Accept", value="text/html "),
    ]
    req = _make_req(headers=headers)
    normalized = RequestNormalizer.normalize(req)
    assert normalized.headers[0].name == "Content-Type"
    assert normalized.headers[0].value == "application/json"
    assert normalized.headers[1].name == "Accept"
    assert normalized.headers[1].value == "text/html"


def test_query_params_sorting_and_canonicalization() -> None:
    params = [
        QueryParamItem(name="z_param", value="last"),
        QueryParamItem(name="a_param", value="first"),
    ]
    req = _make_req(
        url="https://example.com/search?z_param=last&a_param=first",
        query_params=params,
    )
    normalized = RequestNormalizer.normalize(req)
    # Query parameters should be sorted alphabetically by name
    assert normalized.query_params[0].name == "a_param"
    assert normalized.query_params[1].name == "z_param"
    assert "a_param=first&z_param=last" in normalized.normalized_url


def test_response_status_and_header_normalization() -> None:
    resp = NormalizedResponse(
        status_code=200,
        headers=[HeaderItem(name=" Server ", value=" Apache/2.4 ")],
    )
    normalized = ResponseNormalizer.normalize(resp)
    assert normalized is not None
    assert normalized.headers[0].name == "Server"
    assert normalized.headers[0].value == "Apache/2.4"


def test_workflow_sequence_numbering_and_metadata() -> None:
    t0 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 11, 5, 10, 0, 5, tzinfo=timezone.utc)

    r1 = _make_req(url="https://api.test.com/items")
    r1.timestamp = t0
    inter1 = NormalizedInteraction(
        interaction_id="inter-a",
        sequence_index=99,  # Arbitrary initial sequence
        request=r1,
    )

    r2 = _make_req(method="POST", url="https://api.test.com/items")
    r2.timestamp = t1
    inter2 = NormalizedInteraction(
        interaction_id="inter-b",
        sequence_index=50,
        request=r2,
    )

    workflow = WorkflowNormalizer.normalize_workflow(
        workflow_id="wf-norm-test",
        interactions=[inter1, inter2],
        source_type=WorkflowSourceType.HAR_UPLOAD,
        name="Normalized Test",
    )

    assert workflow.schema_version == CURRENT_WORKFLOW_SCHEMA_VERSION
    assert workflow.request_count == 2
    assert workflow.interactions[0].sequence_index == 0
    assert workflow.interactions[1].sequence_index == 1
    assert workflow.capture_start_timestamp == t0
    assert workflow.capture_end_timestamp == t1
    assert workflow.target_origin == "https://api.test.com"
