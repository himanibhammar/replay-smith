"""Tests for request correlation, CORS, and centralized exception handling."""

import pytest
from httpx import ASGITransport, AsyncClient
from replaysmith.core.config import Settings
from replaysmith.core.exceptions import EntityNotFoundError, ReplaySmithException
from replaysmith.main import create_app


@pytest.fixture
def error_app(test_settings: Settings):
    """App instance with special routes to trigger exceptions."""
    app = create_app(settings=test_settings)

    @app.get("/test/custom-error")
    async def trigger_custom_error():
        raise EntityNotFoundError("Target workflow recording not found.", detail={"recording_id": "rec_123"})

    @app.get("/test/unhandled-error")
    async def trigger_unhandled_error():
        raise RuntimeError("Unexpected internal crash with database secret postgresql://user:secret123@db/test")

    return app


@pytest.mark.asyncio
async def test_correlation_id_generation(async_client: AsyncClient) -> None:
    """Test that a correlation ID is generated if not supplied in request."""
    response = await async_client.get("/health/live")
    assert "X-Correlation-ID" in response.headers
    cid = response.headers["X-Correlation-ID"]
    assert cid.startswith("req_")
    assert response.json()["correlation_id"] == cid


@pytest.mark.asyncio
async def test_correlation_id_propagation(async_client: AsyncClient) -> None:
    """Test that incoming X-Correlation-ID is preserved and echoed back."""
    custom_cid = "corr_custom_trace_987654321"
    response = await async_client.get(
        "/health/live", headers={"X-Correlation-ID": custom_cid}
    )
    assert response.headers["X-Correlation-ID"] == custom_cid
    assert response.json()["correlation_id"] == custom_cid


@pytest.mark.asyncio
async def test_cors_headers(async_client: AsyncClient) -> None:
    """Test that configured CORS headers are present on responses."""
    response = await async_client.options(
        "/health/live",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"


@pytest.mark.asyncio
async def test_custom_exception_handler(error_app, test_settings: Settings) -> None:
    """Test that ReplaySmithException subclasses are formatted cleanly into ErrorResponse."""
    transport = ASGITransport(app=error_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/test/custom-error")
        assert response.status_code == 404
        body = response.json()
        assert body["status"] == "error"
        assert body["error_code"] == "NOT_FOUND"
        assert body["message"] == "Target workflow recording not found."
        assert body["detail"] == {"recording_id": "rec_123"}
        assert "correlation_id" in body


@pytest.mark.asyncio
async def test_unhandled_exception_sanitization() -> None:
    """Test that unexpected 500 exceptions do not leak stack traces or credentials."""
    prod_settings = Settings(
        app_name="ReplaySmith Prod API",
        environment="production",
        debug=False,
        database_url="sqlite+aiosqlite:///:memory:",
    )
    app = create_app(settings=prod_settings)

    @app.get("/test/prod-error")
    async def trigger_prod_error():
        raise RuntimeError("Unexpected internal crash with database secret postgresql://user:secret123@db/test")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/test/prod-error")
        assert response.status_code == 500
        body = response.json()
        assert body["status"] == "error"
        assert body["error_code"] == "INTERNAL_SERVER_ERROR"
        assert body["message"] == "An internal server error occurred."
        # Verify secret was never exposed in client response
        assert "secret123" not in str(body)
        assert "RuntimeError" not in str(body)
        assert body["detail"] is None
        assert "correlation_id" in body
