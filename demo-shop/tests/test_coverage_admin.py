"""Unit and security tests for DemoShop administrative runtime coverage collection endpoints."""

import sys
import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_coverage_endpoints_require_authentication(async_client: AsyncClient) -> None:
    """Unauthenticated requests must be rejected with HTTP 401 Unauthorized."""
    resp_start = await async_client.post("/api/v1/admin/coverage/start")
    assert resp_start.status_code == 401

    resp_stop = await async_client.post("/api/v1/admin/coverage/stop")
    assert resp_stop.status_code == 401

    resp_status = await async_client.get("/api/v1/admin/coverage/status")
    assert resp_status.status_code == 401


@pytest.mark.asyncio
async def test_coverage_endpoints_require_admin_privileges(
    async_client: AsyncClient,
    user_auth_headers: dict[str, str],
) -> None:
    """Non-admin authenticated users must be rejected with HTTP 403 Forbidden."""
    resp_start = await async_client.post(
        "/api/v1/admin/coverage/start",
        headers=user_auth_headers,
    )
    assert resp_start.status_code == 403

    resp_stop = await async_client.post(
        "/api/v1/admin/coverage/stop",
        headers=user_auth_headers,
    )
    assert resp_stop.status_code == 403

    resp_status = await async_client.get(
        "/api/v1/admin/coverage/status",
        headers=user_auth_headers,
    )
    assert resp_status.status_code == 403


@pytest.mark.asyncio
async def test_coverage_session_lifecycle(
    async_client: AsyncClient,
    admin_auth_headers: dict[str, str],
) -> None:
    """Admin can start, verify active status, execute requests, and retrieve coverage."""
    # 1. Start coverage session
    start_resp = await async_client.post(
        "/api/v1/admin/coverage/start",
        json={"session_id": "test_sess_01"},
        headers=admin_auth_headers,
    )
    assert start_resp.status_code == 200
    start_data = start_resp.json()["data"]
    assert start_data["active"] is True
    assert start_data["session_id"] == "test_sess_01"

    # 2. Query status
    status_resp = await async_client.get(
        "/api/v1/admin/coverage/status",
        headers=admin_auth_headers,
    )
    assert status_resp.status_code == 200
    status_data = status_resp.json()["data"]
    assert status_data["active"] is True
    assert status_data["session_id"] == "test_sess_01"
    assert "limitations" in status_data

    # 3. Stop coverage session
    stop_resp = await async_client.post(
        "/api/v1/admin/coverage/stop",
        json={"session_id": "test_sess_01"},
        headers=admin_auth_headers,
    )
    assert stop_resp.status_code == 200
    stop_data = stop_resp.json()["data"]
    assert stop_data["active"] is False
    assert stop_data["session_id"] == "test_sess_01"
    assert isinstance(stop_data["files"], dict)

    # 4. Status is now inactive
    status_resp2 = await async_client.get(
        "/api/v1/admin/coverage/status",
        headers=admin_auth_headers,
    )
    assert status_resp2.json()["data"]["active"] is False


@pytest.mark.asyncio
async def test_concurrent_coverage_session_conflict_and_force_override(
    async_client: AsyncClient,
    admin_auth_headers: dict[str, str],
) -> None:
    """Concurrent session initialization without force must return HTTP 409 Conflict."""
    # Start session 1
    r1 = await async_client.post(
        "/api/v1/admin/coverage/start",
        json={"session_id": "sess_alice"},
        headers=admin_auth_headers,
    )
    assert r1.status_code == 200

    try:
        # Attempt conflicting session 2 without force
        r2 = await async_client.post(
            "/api/v1/admin/coverage/start",
            json={"session_id": "sess_bob", "force": False},
            headers=admin_auth_headers,
        )
        assert r2.status_code == 409, f"Expected 409 Conflict, got {r2.status_code}: {r2.text}"
        assert "Another coverage session" in r2.json()["detail"]

        # Attempt stop with mismatched session ID
        r_mismatch = await async_client.post(
            "/api/v1/admin/coverage/stop",
            json={"session_id": "sess_bob"},
            headers=admin_auth_headers,
        )
        assert r_mismatch.status_code == 409
        assert "Session ID mismatch" in r_mismatch.json()["detail"]

        # Override session with force=True
        r_force = await async_client.post(
            "/api/v1/admin/coverage/start",
            json={"session_id": "sess_bob", "force": True},
            headers=admin_auth_headers,
        )
        assert r_force.status_code == 200
        assert r_force.json()["data"]["session_id"] == "sess_bob"

        # Stop sess_bob
        r_stop = await async_client.post(
            "/api/v1/admin/coverage/stop",
            json={"session_id": "sess_bob"},
            headers=admin_auth_headers,
        )
        assert r_stop.status_code == 200
    finally:
        # Guarantee teardown
        await async_client.post("/api/v1/admin/coverage/stop", headers=admin_auth_headers)

