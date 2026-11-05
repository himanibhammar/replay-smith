"""Unit and property tests for dynamic value extractors (JSON, Headers, Cookies, URLs, and Bodies)."""

import pytest

from datetime import datetime, timezone

from replaysmith.engine.ingestion.models.request import (
    CookieItem,
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
    RequestBody,
)
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.rebinding.extractors.body_extractor import RequestBodyExtractor
from replaysmith.engine.rebinding.extractors.cookie_extractor import CookieExtractor
from replaysmith.engine.rebinding.extractors.header_extractor import HeaderExtractor
from replaysmith.engine.rebinding.extractors.json_extractor import (
    JSONExtractor,
    escape_json_pointer_token,
)
from replaysmith.engine.rebinding.extractors.request_extractor import RequestValueExtractor
from replaysmith.engine.rebinding.extractors.response_extractor import ResponseValueExtractor
from replaysmith.engine.rebinding.extractors.url_extractor import URLExtractor
from replaysmith.engine.rebinding.models.dynamic_value import SourceDirection, ValueType
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType


def test_escape_json_pointer_token():
    assert escape_json_pointer_token("simple") == "simple"
    assert escape_json_pointer_token("a/b") == "a~1b"
    assert escape_json_pointer_token("m~n") == "m~0n"
    assert escape_json_pointer_token("a/b~c/d") == "a~1b~0c~1d"


def test_json_extractor_nested_and_arrays():
    payload = {
        "user": {
            "id": "usr_9988",
            "name": "Alice",
            "active": True,  # boolean should be skipped
            "tags": ["admin", "beta"],
        },
        "meta/slash": "val1",
        "tilde~key": "val2",
    }
    values = JSONExtractor.extract_from_json(
        json_obj=payload,
        interaction_id="inter_1",
        sequence_index=0,
        direction=SourceDirection.RESPONSE,
    )

    by_pointer = {v.original_location.path: v.extracted_value for v in values}
    assert by_pointer["#/user/id"] == "usr_9988"
    assert by_pointer["#/user/name"] == "Alice"
    assert by_pointer["#/user/tags/0"] == "admin"
    assert by_pointer["#/user/tags/1"] == "beta"
    assert by_pointer["#/meta~1slash"] == "val1"
    assert by_pointer["#/tilde~0key"] == "val2"
    # Verify boolean was skipped
    assert "#/user/active" not in by_pointer


def test_header_extractor_auth_and_location():
    headers = [
        HeaderItem(name="Content-Type", value="application/json"),  # ignored protocol
        HeaderItem(name="Authorization", value="Bearer eyJhbGciOiJIUzI1NiJ9.test"),
        HeaderItem(name="Location", value="https://api.example.com/api/v1/orders/ord_54321"),
        HeaderItem(name="X-Trace-Token", value="trace_abc123"),
    ]
    values = HeaderExtractor.extract_from_headers(
        headers=headers,
        interaction_id="inter_2",
        sequence_index=1,
        direction=SourceDirection.RESPONSE,
    )

    assert len(values) >= 3
    # Check Bearer token extraction
    bearer = next(v for v in values if v.extraction_method == "header_bearer")
    assert bearer.extracted_value == "eyJhbGciOiJIUzI1NiJ9.test"
    assert bearer.original_location.header_name == "Authorization"

    # Check Location URL and terminal path segment
    loc_url = next(v for v in values if v.extraction_method == "header_location")
    assert "ord_54321" in loc_url.extracted_value

    loc_seg = next(v for v in values if v.extraction_method == "header_location_path_segment")
    assert loc_seg.extracted_value == "ord_54321"

    # Check Custom header
    custom = next(v for v in values if v.original_location.header_name == "X-Trace-Token")
    assert custom.extracted_value == "trace_abc123"


def test_cookie_extractor_session_and_standard():
    cookies = [
        CookieItem(name="session_id", value="sess_secret_777"),
        CookieItem(name="theme", value="dark"),
    ]
    values = CookieExtractor.extract_from_cookies(
        cookies=cookies,
        interaction_id="inter_3",
        sequence_index=2,
        direction=SourceDirection.RESPONSE,
    )

    assert len(values) == 2
    sess_cookie = next(v for v in values if v.original_location.cookie_name == "session_id")
    assert sess_cookie.value_type == ValueType.SESSION_IDENTIFIER
    assert sess_cookie.extracted_value == "sess_secret_777"

    norm_cookie = next(v for v in values if v.original_location.cookie_name == "theme")
    assert norm_cookie.value_type == ValueType.COOKIE
    assert norm_cookie.extracted_value == "dark"


def test_url_extractor_segments_and_repeated_query_params():
    # Test path segments
    path = "/api/v2/workspaces/ws_001/members/usr_999"
    seg_vals = URLExtractor.extract_path_segments(
        path=path,
        interaction_id="inter_4",
        sequence_index=3,
    )
    segments = [v.extracted_value for v in seg_vals]
    assert "api" in segments
    assert "v2" in segments
    assert "ws_001" in segments
    assert "usr_999" in segments

    # Test query params preserving duplicate keys
    query_params = [
        QueryParamItem(name="filter", value="status:active"),
        QueryParamItem(name="filter", value="role:admin"),
        QueryParamItem(name="page", value="2"),
    ]
    query_vals = URLExtractor.extract_query_params(
        query_params=query_params,
        interaction_id="inter_4",
        sequence_index=3,
    )
    assert len(query_vals) == 3

    # Check occurrences
    q0 = query_vals[0]
    q1 = query_vals[1]
    assert q0.original_location.query_param_name == "filter"
    assert q0.original_location.query_param_occurrence == 0
    assert q0.extracted_value == "status:active"

    assert q1.original_location.query_param_name == "filter"
    assert q1.original_location.query_param_occurrence == 1
    assert q1.extracted_value == "role:admin"


def test_aggregate_request_and_response_extractors():
    req = NormalizedRequest(
        request_id="req_100",
        sequence_index=0,
        method="POST",
        original_url="http://localhost:8000/api/orders/ord_123?notify=true",
        normalized_url="http://localhost:8000/api/orders/ord_123?notify=true",
        host="localhost",
        timestamp=datetime.now(timezone.utc),
        path="/api/orders/ord_123",
        query_params=[QueryParamItem(name="notify", value="true")],
        headers=[HeaderItem(name="Authorization", value="Bearer tok_xyz")],
        cookies=[CookieItem(name="cart_id", value="cart_999")],
        body=RequestBody(
            mime_type="application/json",
            json_payload={"customer_id": "cust_456"},
        ),
    )
    req_vals = RequestValueExtractor.extract(req, "inter_5", 0)
    req_extracted = {v.extracted_value for v in req_vals}
    assert "ord_123" in req_extracted
    assert "tok_xyz" in req_extracted
    assert "cart_999" in req_extracted
    assert "cust_456" in req_extracted

    resp = NormalizedResponse(
        status_code=201,
        headers=[HeaderItem(name="X-Request-Id", value="req_id_999")],
        body=ResponseBody(
            mime_type="application/json",
            json_payload={"order_id": "ord_999", "status": "created"},
        ),
    )
    resp_vals = ResponseValueExtractor.extract(resp, "inter_5", 0)
    resp_extracted = {v.extracted_value for v in resp_vals}
    assert "ord_999" in resp_extracted
    assert "req_id_999" in resp_extracted
