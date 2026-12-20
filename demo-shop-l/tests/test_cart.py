"""Unit and integration tests for DemoShop shopping cart operations."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_get_or_create_cart(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that an active cart is retrieved or created."""
    response = await async_client.post("/api/v1/cart", headers=user_auth_headers)
    assert response.status_code == 200
    cart_data = response.json()["data"]
    assert "id" in cart_data
    assert cart_data["status"] == "active"
    assert cart_data["items"] == []
    assert float(cart_data["subtotal"]) == 0.0


@pytest.mark.asyncio
async def test_add_item_to_cart(async_client: AsyncClient, user_auth_headers: dict):
    """Verify adding an available item to the cart."""
    payload = {"product_id": 1, "quantity": 2}
    response = await async_client.post(
        "/api/v1/cart/items",
        json=payload,
        headers=user_auth_headers,
    )
    assert response.status_code == 200
    cart = response.json()["data"]
    assert len(cart["items"]) == 1
    item = cart["items"][0]
    assert item["product_id"] == 1
    assert item["quantity"] == 2
    assert float(item["unit_price"]) == 1000.00
    assert float(cart["subtotal"]) == 2000.00


@pytest.mark.asyncio
async def test_add_item_insufficient_stock(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that adding more items than available in stock returns 400."""
    # Product 5 has stock 1
    payload = {"product_id": 5, "quantity": 10}
    response = await async_client.post(
        "/api/v1/cart/items",
        json=payload,
        headers=user_auth_headers,
    )
    assert response.status_code == 400
    assert "insufficient stock" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_add_item_nonexistent_product(async_client: AsyncClient, user_auth_headers: dict):
    """Verify adding a nonexistent product returns 404."""
    payload = {"product_id": 9999, "quantity": 1}
    response = await async_client.post(
        "/api/v1/cart/items",
        json=payload,
        headers=user_auth_headers,
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_cart_item_quantity(async_client: AsyncClient, user_auth_headers: dict):
    """Verify modifying line item quantity in cart."""
    # Add initial item
    add_resp = await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )
    cart = add_resp.json()["data"]
    item_id = cart["items"][0]["id"]

    # Update quantity to 3
    patch_resp = await async_client.patch(
        f"/api/v1/cart/items/{item_id}",
        json={"quantity": 3},
        headers=user_auth_headers,
    )
    assert patch_resp.status_code == 200
    updated_cart = patch_resp.json()["data"]
    assert updated_cart["items"][0]["quantity"] == 3
    assert float(updated_cart["subtotal"]) == 3000.00


@pytest.mark.asyncio
async def test_remove_cart_item(async_client: AsyncClient, user_auth_headers: dict):
    """Verify removing a line item from the shopping cart."""
    # Add item
    add_resp = await async_client.post(
        "/api/v1/cart/items",
        json={"product_id": 1, "quantity": 1},
        headers=user_auth_headers,
    )
    cart = add_resp.json()["data"]
    item_id = cart["items"][0]["id"]

    # Delete item
    del_resp = await async_client.delete(
        f"/api/v1/cart/items/{item_id}",
        headers=user_auth_headers,
    )
    assert del_resp.status_code == 200
    cleared_cart = del_resp.json()["data"]
    assert cleared_cart["items"] == []
    assert float(cleared_cart["subtotal"]) == 0.00

