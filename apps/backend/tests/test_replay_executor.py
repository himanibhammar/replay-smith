"""Unit tests for request execution, dynamic value rebinding, and response capture."""

from datetime import datetime, timezone
import pytest
import httpx

from replaysmith.engine.ingestion.models.request import HeaderItem, NormalizedRequest, QueryParamItem, RequestBody
from replaysmith.engine.rebinding.models.template import TemplatedRequest
from replaysmith.engine.replay.executor.execution_context import ReplayExecutionContext
from replaysmith.engine.replay.executor.request_executor import RequestExecutor
from replaysmith.engine.replay.executor.secret_provider import InMemorySecretProvider
from replaysmith.engine.replay.models.configuration import ExecutionMode, ReplayConfiguration
from replaysmith.engine.replay.models.interaction_result import InteractionStatus


@pytest.mark.asyncio
async def test_dynamic_value_resolution_and_secret_injection():
    # Mock transport responding to interaction 0 and interaction 1
    def mock_handler(request: httpx.Request) -> httpx.Response:
        url_path = request.url.path
        if url_path == "/api/v1/orders" and request.method == "POST":
            return httpx.Response(201, json={"order_id": "ord_live_9999", "status": "created"})
        elif url_path == "/api/v1/orders/ord_live_9999" and request.method == "GET":
            # Verify injected secret header was present
            auth = request.headers.get("Authorization")
            assert auth == "Bearer RUNTIME_TOKEN_XYZ"
            return httpx.Response(200, json={"id": "ord_live_9999", "amount": 1050.0})
        return httpx.Response(404)

    mock_transport = httpx.MockTransport(mock_handler)
    mock_client = httpx.AsyncClient(transport=mock_transport)

    config = ReplayConfiguration(
        workflow_id="wf_test_dynamic",
        authorized_target_origin="http://localhost:8001",
        execution_mode=ExecutionMode.LOCAL_PROCESS,
    )
    secret_provider = InMemorySecretProvider({"auth_token": "RUNTIME_TOKEN_XYZ"})
    context = ReplayExecutionContext(
        replay_id=config.replay_id,
        workflow_id=config.workflow_id,
        authorized_target_origin=config.authorized_target_origin,
        secret_provider=secret_provider,
        secret_bindings={"auth_token": "auth_token"},
    )

    executor = RequestExecutor(config=config, http_client=mock_client)

    # Interaction 0: POST /api/v1/orders
    req0 = NormalizedRequest(
        request_id="inter_0",
        sequence_index=0,
        method="POST",
        original_url="http://localhost:8001/api/v1/orders",
        normalized_url="http://localhost:8001/api/v1/orders",
        host="localhost",
        port=8001,
        path="/api/v1/orders",
        headers=[HeaderItem(name="Content-Type", value="application/json")],
        timestamp=datetime.now(timezone.utc),
    )
    res0 = await executor.execute_interaction(req0, context)
    assert res0.status == InteractionStatus.SUCCESS
    assert res0.actual_status_code == 201
    assert res0.runtime_values_extracted.get("#/order_id") == "ord_live_9999"

    # Interaction 1: GET /api/v1/orders/{{value.inter_0.response.body#/order_id}} with {{secret.auth_token}}
    req1 = TemplatedRequest(
        request_id="inter_1",
        sequence_index=1,
        method="GET",
        original_url="http://localhost:8001/api/v1/orders/{{value.inter_0.response.body#/order_id}}",
        templated_url="http://localhost:8001/api/v1/orders/{{value.inter_0.response.body#/order_id}}",
        url_scheme="http",
        host="localhost",
        port=8001,
        path="/api/v1/orders/{{value.inter_0.response.body#/order_id}}",
        headers=[HeaderItem(name="Authorization", value="Bearer {{secret.auth_token}}")],
        placeholders_used=["{{value.inter_0.response.body#/order_id}}", "{{secret.auth_token}}"],
        timestamp=datetime.now(timezone.utc),
    )
    res1 = await executor.execute_interaction(req1, context)
    assert res1.status == InteractionStatus.SUCCESS
    assert res1.actual_status_code == 200
    assert "ord_live_9999" in res1.actual_url


@pytest.mark.asyncio
async def test_repeated_query_params_preservation():
    dispatched_params = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        dispatched_params.append(str(request.url.query))
        return httpx.Response(200, json={"status": "ok"})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_handler))
    config = ReplayConfiguration(
        workflow_id="wf_query",
        authorized_target_origin="http://localhost:8001",
    )
    context = ReplayExecutionContext(
        replay_id=config.replay_id,
        workflow_id=config.workflow_id,
        authorized_target_origin=config.authorized_target_origin,
    )
    executor = RequestExecutor(config=config, http_client=mock_client)

    req = NormalizedRequest(
        request_id="inter_query",
        sequence_index=0,
        method="GET",
        original_url="http://localhost:8001/api/search?category=books&category=games",
        normalized_url="http://localhost:8001/api/search?category=books&category=games",
        host="localhost",
        port=8001,
        path="/api/search",
        query_params=[
            QueryParamItem(name="category", value="books"),
            QueryParamItem(name="category", value="games"),
        ],
        timestamp=datetime.now(timezone.utc),
    )

    res = await executor.execute_interaction(req, context)
    assert res.status == InteractionStatus.SUCCESS
    assert len(dispatched_params) == 1
    # Both repeated query parameter keys are present in query string
    assert "category=books" in dispatched_params[0]
    assert "category=games" in dispatched_params[0]


@pytest.mark.asyncio
async def test_unresolved_placeholder_blocks_interaction():
    config = ReplayConfiguration(
        workflow_id="wf_missing_ref",
        authorized_target_origin="http://localhost:8001",
    )
    context = ReplayExecutionContext(
        replay_id=config.replay_id,
        workflow_id=config.workflow_id,
        authorized_target_origin=config.authorized_target_origin,
    )
    executor = RequestExecutor(config=config)

    templated_req = TemplatedRequest(
        request_id="inter_blocked",
        sequence_index=1,
        method="GET",
        original_url="http://localhost:8001/api/v1/items/{{value.nonexistent_producer.response.body#/id}}",
        templated_url="http://localhost:8001/api/v1/items/{{value.nonexistent_producer.response.body#/id}}",
        url_scheme="http",
        host="localhost",
        port=8001,
        path="/api/v1/items/{{value.nonexistent_producer.response.body#/id}}",
        timestamp=datetime.now(timezone.utc),
    )

    res = await executor.execute_interaction(templated_req, context)
    assert res.status == InteractionStatus.BLOCKED
    assert res.error_classification == "UNRESOLVED_REFERENCE"
    assert "nonexistent_producer" in res.error_detail
