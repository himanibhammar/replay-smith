"""Unit and integration tests for DemoShop coupon promotions."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_active_coupons(async_client: AsyncClient):
    """Verify listing all active promotional coupons."""
    response = await async_client.get("/api/v1/coupons")
    assert response.status_code == 200
    coupons = response.json()["data"]
    assert isinstance(coupons, list)
    codes = [c["code"] for c in coupons]
    assert "WELCOME10" in codes
    assert "FLAT200" in codes
    assert "SUPER50" in codes
    assert "EXPIRED20" not in codes  # Inactive/expired


@pytest.mark.asyncio
async def test_validate_percentage_coupon_success(async_client: AsyncClient):
    """Verify validation and calculation for a 10% coupon."""
    payload = {"code": "WELCOME10", "subtotal": "1000.00"}
    response = await async_client.post("/api/v1/coupons/validate", json=payload)
    assert response.status_code == 200
    res = response.json()["data"]
    assert res["valid"] is True
    assert float(res["discount_amount"]) == 100.00
    assert res["discount_type"] == "percentage"


@pytest.mark.asyncio
async def test_validate_fixed_amount_coupon_success(async_client: AsyncClient):
    """Verify validation and calculation for a flat ₹200 coupon."""
    payload = {"code": "FLAT200", "subtotal": "1000.00"}
    response = await async_client.post("/api/v1/coupons/validate", json=payload)
    assert response.status_code == 200
    res = response.json()["data"]
    assert res["valid"] is True
    assert float(res["discount_amount"]) == 200.00
    assert res["discount_type"] == "fixed_amount"


@pytest.mark.asyncio
async def test_validate_coupon_below_minimum_threshold(async_client: AsyncClient):
    """Verify validation fails when cart subtotal is below minimum purchase requirement."""
    # FLAT200 requires minimum purchase of 1000.00
    payload = {"code": "FLAT200", "subtotal": "500.00"}
    response = await async_client.post("/api/v1/coupons/validate", json=payload)
    assert response.status_code == 200
    res = response.json()["data"]
    assert res["valid"] is False
    assert "below the minimum required" in res["message"].lower()


@pytest.mark.asyncio
async def test_validate_coupon_expired(async_client: AsyncClient):
    """Verify validation fails for an expired coupon."""
    payload = {"code": "EXPIRED20", "subtotal": "1000.00"}
    response = await async_client.post("/api/v1/coupons/validate", json=payload)
    assert response.status_code == 200
    res = response.json()["data"]
    assert res["valid"] is False
    assert "expired" in res["message"].lower()


@pytest.mark.asyncio
async def test_apply_coupon_to_cart_success(async_client: AsyncClient, user_auth_headers: dict):
    """Verify applying a valid coupon to an active cart containing qualifying items."""
    # Add qualifying product 1 (price 1000.00)
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )

    # Apply FLAT200
    response = await async_client.post(
        "/api/v1/cart/apply-coupon",
        json={"code": "FLAT200"},
        headers=user_auth_headers,
    )
    assert response.status_code == 200
    cart = response.json()["data"]
    assert cart["applied_coupon_code"] == "FLAT200"


@pytest.mark.asyncio
async def test_apply_coupon_to_empty_cart_fails(async_client: AsyncClient, user_auth_headers: dict):
    """Verify applying a coupon to an empty cart returns 400 Bad Request."""
    response = await async_client.post(
        "/api/v1/cart/apply-coupon",
        json={"code": "FLAT200"},
        headers=user_auth_headers,
    )
    assert response.status_code == 400
    assert "empty cart" in response.json()["detail"].lower()

