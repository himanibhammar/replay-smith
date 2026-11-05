"""Unit and integration tests for DemoShop user authentication and registration."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_user_registration_success(async_client: AsyncClient):
    """Verify that a new customer can successfully register."""
    payload = {
        "email": "charlie@example.com",
        "name": "Charlie Tester",
        "password": "CharliePassword123!",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    data = response.json()["data"]
    assert data["email"] == "charlie@example.com"
    assert data["name"] == "Charlie Tester"
    assert "id" in data
    assert not data["is_admin"]


@pytest.mark.asyncio
async def test_user_registration_duplicate_email(async_client: AsyncClient):
    """Verify that registering with an existing email returns 409 Conflict."""
    payload = {
        "email": "alice@example.com",  # Already seeded
        "name": "Alice Imposter",
        "password": "DifferentPassword123!",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 409
    assert "already registered" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_user_registration_invalid_password(async_client: AsyncClient):
    """Verify that a password that is too short fails validation."""
    payload = {
        "email": "short@example.com",
        "name": "Short Password",
        "password": "short",
    }
    response = await async_client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_user_login_success(async_client: AsyncClient):
    """Verify successful authentication with valid credentials."""
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "AlicePassword123!"},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "alice@example.com"


@pytest.mark.asyncio
async def test_user_login_wrong_password(async_client: AsyncClient):
    """Verify that an incorrect password returns 401 Unauthorized."""
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword999!"},
    )
    assert response.status_code == 401
    assert "invalid" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_user_login_nonexistent_user(async_client: AsyncClient):
    """Verify that attempting to log in as a non-existent user returns 401."""
    response = await async_client.post(
        "/api/v1/auth/login",
        json={"email": "nonexistent@example.com", "password": "Password123!"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_current_user_profile(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that /auth/me returns the authenticated user's profile."""
    response = await async_client.get("/api/v1/auth/me", headers=user_auth_headers)
    assert response.status_code == 200
    profile = response.json()["data"]
    assert profile["email"] == "alice@example.com"
    assert profile["name"] == "Alice Customer"


@pytest.mark.asyncio
async def test_current_user_unauthorized(async_client: AsyncClient):
    """Verify that /auth/me without token returns 401 Unauthorized."""
    response = await async_client.get("/api/v1/auth/me")
    assert response.status_code == 401
