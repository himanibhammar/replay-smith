"""Integration tests for Liveness and Readiness health monitoring endpoints."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
import replaysmith.db.session as db_session


@pytest.mark.asyncio
async def test_liveness_endpoint_root(async_client: AsyncClient) -> None:
    """Test root /health/live endpoint returns 200 OK and valid schema."""
    response = await async_client.get("/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["data"]["alive"] is True
    assert body["data"]["environment"] == "testing"
    assert "timestamp" in body["data"]
    assert "X-Correlation-ID" in response.headers


@pytest.mark.asyncio
async def test_liveness_endpoint_versioned(async_client: AsyncClient) -> None:
    """Test versioned /api/v1/health/live endpoint returns 200 OK and valid schema."""
    response = await async_client.get("/api/v1/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["data"]["alive"] is True


@pytest.mark.asyncio
async def test_readiness_endpoint_healthy(async_client: AsyncClient) -> None:
    """Test /health/ready returns 200 OK when database is accessible."""
    response = await async_client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["data"]["ready"] is True
    assert body["data"]["components"]["database"]["status"] == "healthy"
    assert body["data"]["components"]["database"]["dialect"] == "sqlite"


@pytest.mark.asyncio
async def test_readiness_endpoint_unhealthy_db(async_client: AsyncClient) -> None:
    """Test /health/ready returns 503 Service Unavailable when database fails."""
    # Point session factory to an invalid engine that will fail
    broken_engine = create_async_engine("sqlite+aiosqlite:///nonexistent_dir/bad.db")
    broken_factory = async_sessionmaker(bind=broken_engine, class_=AsyncSession)
    original_factory = db_session._session_factory
    db_session._session_factory = broken_factory

    try:
        response = await async_client.get("/health/ready")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "error"
        assert body["data"]["ready"] is False
        assert body["data"]["components"]["database"]["status"] == "unhealthy"
        assert body["data"]["components"]["database"]["error"] is not None
    finally:
        db_session._session_factory = original_factory
        await broken_engine.dispose()


@pytest.mark.asyncio
async def test_api_root_endpoint(async_client: AsyncClient) -> None:
    """Test API root GET / returns metadata and navigational routes."""
    response = await async_client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert "name" in body
    assert "docs" in body
    assert body["docs"] == "/docs"
    assert body["api_v1"] == "/api/v1"
