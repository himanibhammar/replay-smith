"""Unit and integration tests for DemoShop transactional checkout."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_checkout_empty_cart_fails(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that attempting to checkout an empty cart returns 400 Bad Request."""
    response = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert response.status_code == 400
    assert "cart is empty" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_checkout_success_without_coupon(async_client: AsyncClient, user_auth_headers: dict):
    """Verify full successful checkout pipeline without promotional coupon."""
    # 1. Add product 1 (Mechanical Keyboard, ₹1000.00)
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )

    # 2. Execute checkout
    response = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert response.status_code == 201
    order = response.json()["data"]
    assert order["order_status"] == "completed"
    assert float(order["subtotal"]) == 1000.00
    assert float(order["discount_amount"]) == 0.00
    assert float(order["tax_amount"]) == 50.00  # 5% tax
    assert float(order["total_amount"]) == 1050.00
    assert len(order["items"]) == 1
    order_id = order["id"]

    # 3. Verify order exists in customer history
    orders_resp = await async_client.get("/api/v1/orders", headers=user_auth_headers)
    assert orders_resp.status_code == 200
    user_orders = orders_resp.json()["data"]
    assert any(o["id"] == order_id for o in user_orders)

    # 4. Verify order detail by ID
    order_detail_resp = await async_client.get(
        f"/api/v1/orders/{order_id}",
        headers=user_auth_headers,
    )
    assert order_detail_resp.status_code == 200
    assert order_detail_resp.json()["data"]["id"] == order_id

    # 5. Verify that customer's cart is now empty/new
    cart_resp = await async_client.get("/api/v1/cart", headers=user_auth_headers)
    assert cart_resp.status_code == 200
    new_cart = cart_resp.json()["data"]
    assert new_cart["items"] == []
    assert float(new_cart["subtotal"]) == 0.00


@pytest.mark.asyncio
async def test_checkout_success_with_fixed_amount_coupon(
    async_client: AsyncClient, user_auth_headers: dict
):
    """Verify correct calculation with FLAT200 coupon in clean mode."""
    # Subtotal: 1000 + 200 = 1200
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 4, "quantity": 1},
        headers=user_auth_headers,
    )

    # Apply FLAT200
    await async_client.post(
        "/api/v1/cart/apply-coupon",
        json={"code": "FLAT200"},
        headers=user_auth_headers,
    )

    # Checkout
    response = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert response.status_code == 201
    order = response.json()["data"]
    assert float(order["subtotal"]) == 1200.00
    assert float(order["discount_amount"]) == 200.00
    # Tax on 1000.00 base at 5% = 50.00
    assert float(order["tax_amount"]) == 50.00
    # Total = 1000 + 50 = 1050.00
    assert float(order["total_amount"]) == 1050.00
    assert order["coupon_code"] == "FLAT200"


@pytest.mark.asyncio
async def test_checkout_success_with_percentage_coupon(
    async_client: AsyncClient, user_auth_headers: dict
):
    """Verify correct calculation with WELCOME10 (10%) coupon."""
    await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )

    # Apply WELCOME10
    await async_client.post(
        "/api/v1/cart/apply-coupon",
        json={"code": "WELCOME10"},
        headers=user_auth_headers,
    )

    # Checkout
    response = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert response.status_code == 201
    order = response.json()["data"]
    assert float(order["subtotal"]) == 1000.00
    assert float(order["discount_amount"]) == 100.00  # 10% of 1000
    # Tax on 900.00 base at 5% = 45.00
    assert float(order["tax_amount"]) == 45.00
    # Total = 900 + 45 = 945.00
    assert float(order["total_amount"]) == 945.00

