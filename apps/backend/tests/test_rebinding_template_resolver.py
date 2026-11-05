"""Unit and property tests for safe template generation and runtime reference resolution."""

from datetime import datetime, timezone
import pytest

from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.request import (
    CookieItem,
    HeaderItem,
    NormalizedRequest,
    QueryParamItem,
    RequestBody,
)
from replaysmith.engine.ingestion.models.response import NormalizedResponse, ResponseBody
from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.rebinding.models.dependency import DependencyClassification, ValueDependency
from replaysmith.engine.rebinding.models.template import TemplatedRequest
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType, ValueReference
from replaysmith.engine.rebinding.rebinding.placeholder_manager import PlaceholderManager
from replaysmith.engine.rebinding.rebinding.reference_resolver import (
    ReferenceResolver,
    UnresolvedReferenceError,
    get_value_at_json_pointer,
)
from replaysmith.engine.rebinding.rebinding.template_engine import (
    TemplateEngine,
    set_value_at_json_pointer,
    unescape_json_pointer_token,
)


def test_unescape_and_set_json_pointer():
    assert unescape_json_pointer_token("a~1b~0c") == "a/b~c"

    target = {"user": {"details": {"id": "old_id"}}, "tags": ["tag1", "tag2"]}
    set_value_at_json_pointer(target, "#/user/details/id", "new_id")
    assert target["user"]["details"]["id"] == "new_id"

    set_value_at_json_pointer(target, "#/tags/1", "new_tag")
    assert target["tags"][1] == "new_tag"

    assert get_value_at_json_pointer(target, "#/user/details/id") == "new_id"
    assert get_value_at_json_pointer(target, "#/tags/1") == "new_tag"


def test_parse_placeholder():
    p1 = PlaceholderManager.parse_placeholder("{{value.inter-123.response.body#/order_id}}")
    assert p1 is not None
    assert p1.is_secret is False
    assert p1.producer_id == "inter-123"
    assert p1.target_component == "body"
    assert p1.target_path == "#/order_id"

    p2 = PlaceholderManager.parse_placeholder("{{secret.auth_token}}")
    assert p2 is not None
    assert p2.is_secret is True
    assert p2.secret_key == "auth_token"

    p3 = PlaceholderManager.parse_placeholder("{{value.inter-abc.response.header[Authorization]}}")
    assert p3 is not None
    assert p3.target_component == "header"
    assert p3.target_path == "Authorization"


def test_template_engine_synthesizes_placeholders():
    inter0_id = "inter_0"
    inter1_id = "inter_1"

    req0 = NormalizedRequest(
        request_id="req_0",
        sequence_index=0,
        method="POST",
        original_url="http://api.example.com/orders",
        normalized_url="http://api.example.com/orders",
        host="api.example.com",
        timestamp=datetime.now(timezone.utc),
        path="/orders",
    )
    resp0 = NormalizedResponse(
        status_code=201,
        body=ResponseBody(json_payload={"order_id": "ord_888"}),
    )

    req1 = NormalizedRequest(
        request_id="req_1",
        sequence_index=1,
        method="GET",
        original_url="http://api.example.com/orders/ord_888?include=details",
        normalized_url="http://api.example.com/orders/ord_888?include=details",
        host="api.example.com",
        timestamp=datetime.now(timezone.utc),
        path="/orders/ord_888",
        headers=[HeaderItem(name="Authorization", value="Bearer my_secret_token")],
        cookies=[CookieItem(name="session_id", value="sess_123")],
        body=RequestBody(json_payload={"nested": {"ref": "ord_888"}}),
    )

    workflow = NormalizedWorkflow(
        workflow_id="wf_test_templating",
        interactions=[
            NormalizedInteraction(
                interaction_id=inter0_id,
                sequence_index=0,
                request=req0,
                response=resp0,
            ),
            NormalizedInteraction(
                interaction_id=inter1_id,
                sequence_index=1,
                request=req1,
            ),
        ],
    )

    # Define confirmed dependencies
    dep1 = ValueDependency(
        producer_interaction_id=inter0_id,
        consumer_interaction_id=inter1_id,
        producer_sequence_index=0,
        consumer_sequence_index=1,
        producer_reference=ValueReference(
            location_type=ReferenceLocationType.JSON_POINTER,
            interaction_id=inter0_id,
            sequence_index=0,
            path="#/order_id",
        ),
        consumer_reference=ValueReference(
            location_type=ReferenceLocationType.URL_PATH_SEGMENT,
            interaction_id=inter1_id,
            sequence_index=1,
            path="/path/1",
            segment_index=1,
        ),
        matching_method="exact",
        confidence_score=1.0,
        classification=DependencyClassification.EXACT_MATCH,
        is_confirmed=True,
        placeholder="{{value.inter_0.response.body#/order_id}}",
    )

    dep2 = ValueDependency(
        producer_interaction_id=inter0_id,
        consumer_interaction_id=inter1_id,
        producer_sequence_index=0,
        consumer_sequence_index=1,
        producer_reference=ValueReference(
            location_type=ReferenceLocationType.JSON_POINTER,
            interaction_id=inter0_id,
            sequence_index=0,
            path="#/order_id",
        ),
        consumer_reference=ValueReference(
            location_type=ReferenceLocationType.JSON_POINTER,
            interaction_id=inter1_id,
            sequence_index=1,
            path="#/nested/ref",
        ),
        matching_method="exact",
        confidence_score=1.0,
        classification=DependencyClassification.EXACT_MATCH,
        is_confirmed=True,
        placeholder="{{value.inter_0.response.body#/order_id}}",
    )

    dep3 = ValueDependency(
        producer_interaction_id=inter0_id,
        consumer_interaction_id=inter1_id,
        producer_sequence_index=0,
        consumer_sequence_index=1,
        producer_reference=ValueReference(
            location_type=ReferenceLocationType.RESPONSE_HEADER,
            interaction_id=inter0_id,
            sequence_index=0,
            path="Authorization",
            header_name="Authorization",
        ),
        consumer_reference=ValueReference(
            location_type=ReferenceLocationType.REQUEST_HEADER,
            interaction_id=inter1_id,
            sequence_index=1,
            path="Authorization",
            header_name="Authorization",
        ),
        matching_method="exact",
        confidence_score=0.98,
        classification=DependencyClassification.PROTECTED_CREDENTIAL,
        is_confirmed=True,
        placeholder="{{secret.auth_token}}",
    )

    template = TemplateEngine.synthesize_template(workflow, [dep1, dep2, dep3])

    assert template.total_placeholders == 3
    templated_req1 = template.interactions[1].request

    # Check path replaced
    assert "{{value.inter_0.response.body#/order_id}}" in templated_req1.path
    assert "{{value.inter_0.response.body#/order_id}}" in templated_req1.templated_url

    # Check header replaced
    auth_h = next(h for h in templated_req1.headers if h.name == "Authorization")
    assert "Bearer {{secret.auth_token}}" == auth_h.value

    # Check json payload replaced
    assert templated_req1.body.json_payload["nested"]["ref"] == "{{value.inter_0.response.body#/order_id}}"


def test_reference_resolver_reconstitutes_request():
    templated_req = TemplatedRequest(
        request_id="req_tmpl",
        sequence_index=1,
        method="POST",
        original_url="http://api.example.com/orders/{{value.prod_0.response.body#/order_id}}",
        templated_url="http://api.example.com/orders/{{value.prod_0.response.body#/order_id}}",
        url_scheme="http",
        host="api.example.com",
        path="/orders/{{value.prod_0.response.body#/order_id}}",
        headers=[HeaderItem(name="Authorization", value="Bearer {{secret.api_token}}")],
        cookies=[CookieItem(name="session_id", value="{{value.prod_0.response.cookie[session_id]}}")],
        body=RequestBody(
            mime_type="application/json",
            json_payload={"new_ref": "{{value.prod_0.response.body#/order_id}}"},
        ),
        timestamp=datetime.now(timezone.utc),
    )

    # Runtime context with observed producer response and secrets
    runtime_context = {
        "secrets": {"api_token": "RUNTIME_SECRET_TOKEN_XYZ"},
        "prod_0": NormalizedResponse(
            status_code=200,
            cookies=[CookieItem(name="session_id", value="SESS_RUNTIME_456")],
            body=ResponseBody(json_payload={"order_id": "ORD_RUNTIME_9999"}),
        ),
    }

    resolved_req = ReferenceResolver.resolve_request(templated_req, runtime_context)

    # Verifications
    assert resolved_req.path == "/orders/ORD_RUNTIME_9999"
    assert "ORD_RUNTIME_9999" in resolved_req.normalized_url

    auth_h = next(h for h in resolved_req.headers if h.name == "Authorization")
    assert auth_h.value == "Bearer RUNTIME_SECRET_TOKEN_XYZ"

    sess_c = next(c for c in resolved_req.cookies if c.name == "session_id")
    assert sess_c.value == "SESS_RUNTIME_456"

    assert resolved_req.body.json_payload["new_ref"] == "ORD_RUNTIME_9999"


def test_reference_resolver_missing_dependency_raises():
    templated_req = TemplatedRequest(
        request_id="req_tmpl",
        sequence_index=1,
        method="GET",
        original_url="http://api.example.com/missing",
        templated_url="http://api.example.com/missing",
        url_scheme="http",
        host="api.example.com",
        path="/items/{{value.missing_producer.response.body#/item_id}}",
        timestamp=datetime.now(timezone.utc),
    )

    with pytest.raises(UnresolvedReferenceError) as exc_info:
        ReferenceResolver.resolve_request(templated_req, runtime_context={})

    assert "missing_producer" in str(exc_info.value)
