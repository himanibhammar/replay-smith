"""Unit and integration tests for inventory management and transactional consistency."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_inventory_decrement_on_checkout(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that product stock decreases by the exact ordered quantity upon checkout."""
    # 1. Fetch initial stock of Product 1
    p_resp = await async_client.get("/api/v1/products/1")
    initial_stock = p_resp.json()["data"]["stock_quantity"]

    # 2. Add 3 units of Product 1 to cart
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 3},
        headers=user_auth_headers,
    )

    # 3. Checkout
    checkout_resp = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert checkout_resp.status_code == 201

    # 4. Fetch stock of Product 1 again
    p_after_resp = await async_client.get("/api/v1/products/1")
    updated_stock = p_after_resp.json()["data"]["stock_quantity"]
    assert updated_stock == initial_stock - 3


@pytest.mark.asyncio
async def test_oversell_prevention_at_checkout(
    async_client: AsyncClient, user_auth_headers: dict, admin_auth_headers: dict
):
    """Verify that if stock diminishes between cart addition and checkout, checkout is aborted."""
    # Product 5 has only 1 unit in stock initially
    p5_resp = await async_client.get("/api/v1/products/5")
    assert p5_resp.json()["data"]["stock_quantity"] == 1

    # Alice adds 1 unit to cart
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 5, "quantity": 1},
        headers=user_auth_headers,
    )

    # Admin reduces Product 5 stock to 0 (concurrent depletion)
    await async_client.patch(
        "/api/v1/products/5",
        json={"stock_quantity": 0},
        headers=admin_auth_headers,
    )

    # Alice attempts checkout
    checkout_resp = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert checkout_resp.status_code == 400
    assert "insufficient" in checkout_resp.json()["detail"].lower()


@pytest.mark.asyncio
async def test_inventory_unchanged_on_checkout_rollback(
    async_client: AsyncClient, user_auth_headers: dict, admin_auth_headers: dict
):
    """Verify that failed checkout does not mutate stock."""
    # Get initial stock of Product 2
    p2_initial = (await async_client.get("/api/v1/products/2")).json()["data"]["stock_quantity"]

    # Add Product 2 and Product 5 to cart
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 2, "quantity": 2},
        headers=user_auth_headers,
    )
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 5, "quantity": 1},
        headers=user_auth_headers,
    )

    # Force Product 5 to 0 stock so checkout fails
    await async_client.patch(
        "/api/v1/products/5",
        json={"stock_quantity": 0},
        headers=admin_auth_headers,
    )

    # Attempt checkout (should fail)
    fail_resp = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert fail_resp.status_code == 400

    # Verify Product 2 stock was untouched
    p2_after = (await async_client.get("/api/v1/products/2")).json()["data"]["stock_quantity"]
    assert p2_after == p2_initial

