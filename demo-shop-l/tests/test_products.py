"""Unit and integration tests for DemoShop product catalog."""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_list_products(async_client: AsyncClient):
    """Verify listing all active products."""
    response = await async_client.get("/api/v1/products")
    assert response.status_code == 200
    products = response.json()["data"]
    assert isinstance(products, list)
    assert len(products) >= 5
    names = [p["name"] for p in products]
    assert "Mechanical Keyboard" in names
    assert "Desk Mat Mousepad" in names


@pytest.mark.asyncio
async def test_get_product_detail_success(async_client: AsyncClient):
    """Verify retrieving an individual product by ID."""
    response = await async_client.get("/api/v1/products/1")
    assert response.status_code == 200
    product = response.json()["data"]
    assert product["id"] == 1
    assert product["name"] == "Mechanical Keyboard"
    assert float(product["price"]) == 1000.00
    assert product["stock_quantity"] == 25


@pytest.mark.asyncio
async def test_get_product_detail_not_found(async_client: AsyncClient):
    """Verify that requesting a non-existent product ID returns 404."""
    response = await async_client.get("/api/v1/products/9999")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_admin_create_product_success(async_client: AsyncClient, admin_auth_headers: dict):
    """Verify that an admin can create a new product."""
    payload = {
        "name": "Noise Cancelling Headphones",
        "description": "Premium wireless ANC headphones.",
        "price": "3500.00",
        "stock_quantity": 15,
        "is_active": True,
    }
    response = await async_client.post(
        "/api/v1/products",
        json=payload,
        headers=admin_auth_headers,
    )
    assert response.status_code == 201
    created = response.json()["data"]
    assert created["name"] == "Noise Cancelling Headphones"
    assert float(created["price"]) == 3500.00


@pytest.mark.asyncio
async def test_customer_create_product_forbidden(async_client: AsyncClient, user_auth_headers: dict):
    """Verify that regular customers cannot create products (403 Forbidden)."""
    payload = {
        "name": "Unauthorized Product",
        "description": "Should fail",
        "price": "100.00",
        "stock_quantity": 1,
    }
    response = await async_client.post(
        "/api/v1/products",
        json=payload,
        headers=user_auth_headers,
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_update_product(async_client: AsyncClient, admin_auth_headers: dict):
    """Verify that an admin can update stock or price of a product."""
    update_payload = {"price": "1150.00", "stock_quantity": 30}
    response = await async_client.patch(
        "/api/v1/products/1",
        json=update_payload,
        headers=admin_auth_headers,
    )
    assert response.status_code == 200
    updated = response.json()["data"]
    assert float(updated["price"]) == 1150.00
    assert updated["stock_quantity"] == 30
