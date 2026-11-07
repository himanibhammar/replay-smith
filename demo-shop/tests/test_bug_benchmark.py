"""Controlled benchmark failure reproduction and verification tests for BUG-001."""

import json
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.main import create_app


@pytest.mark.asyncio
async def test_benchmark_workflow_fixture_validity():
    """Verify that the benchmark workflow JSON fixture exists and has valid structure."""
    fixture_path = (
        Path(__file__).resolve().parent.parent
        / "benchmarks"
        / "workflows"
        / "failing_coupon_workflow.json"
    )
    assert fixture_path.exists(), f"Workflow fixture not found at {fixture_path}"

    with open(fixture_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["workflow_id"] == "WF-COUPON-001"
    assert data["target_bug"] == "BUG-001"
    assert len(data["steps"]) == 10
    assert "research_ground_truth" in data


@pytest.mark.asyncio
async def test_motivating_workflow_clean_mode_succeeds(test_engine):
    """Verify that the motivating 10-step workflow executes with full success when bug_mode=False."""
    get_settings.cache_clear()
    clean_settings = DemoShopSettings(
        app_name="DemoShop Clean Benchmark",
        environment="testing",
        debug=True,
        database_url="sqlite+aiosqlite:///:memory:",
        bug_mode=False,
    )
    app = create_app(settings=clean_settings)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Step 1: Login Alice
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "AlicePassword123!"},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Step 2: Browse catalog
        browse_resp = await client.get("/api/v1/products", headers=headers)
        assert browse_resp.status_code == 200

        # Step 3: Initialize Cart
        cart_init_resp = await client.post("/api/v1/cart", headers=headers)
        assert cart_init_resp.status_code == 200

        # Step 4: Add Product 1 (Keyboard ₹1000)
        p1_resp = await client.post(
            "/api/v1/cart/items",
            json={"product_id": 1, "quantity": 1},
            headers=headers,
        )
        assert p1_resp.status_code == 200

        # Step 5: Add Product 4 (Mousepad ₹200)
        p4_resp = await client.post(
            "/api/v1/cart/items",
            json={"product_id": 4, "quantity": 1},
            headers=headers,
        )
        assert p4_resp.status_code == 200

        # Step 6: Inspect Cart
        inspect_resp = await client.get("/api/v1/cart", headers=headers)
        assert inspect_resp.status_code == 200
        assert float(inspect_resp.json()["data"]["subtotal"]) == 1200.00

        # Step 7: Validate Coupon FLAT200
        val_resp = await client.post(
            "/api/v1/coupons/validate",
            json={"code": "FLAT200", "subtotal": "1200.00"},
            headers=headers,
        )
        assert val_resp.status_code == 200
        assert val_resp.json()["data"]["valid"] is True

        # Step 8: Apply Coupon FLAT200
        apply_resp = await client.post(
            "/api/v1/cart/apply-coupon",
            json={"code": "FLAT200"},
            headers=headers,
        )
        assert apply_resp.status_code == 200

        # Step 9: Checkout (Succeeds in clean mode: 1200 - 200 = 1000 + 5% tax = 1050)
        checkout_resp = await client.post("/api/v1/checkout", headers=headers)
        assert checkout_resp.status_code == 201
        order_data = checkout_resp.json()["data"]
        assert float(order_data["total_amount"]) == 1050.00
        order_id = order_data["id"]

        # Step 10: Verify Order
        order_resp = await client.get(f"/api/v1/orders/{order_id}", headers=headers)
        assert order_resp.status_code == 200
        assert order_resp.json()["data"]["id"] == order_id


@pytest.mark.asyncio
async def test_motivating_workflow_bug_mode_fails(test_engine):
    """Verify that BUG-001 triggers deterministically with HTTP 500 when bug_mode=True."""
    get_settings.cache_clear()
    buggy_settings = DemoShopSettings(
        app_name="DemoShop Buggy Benchmark",
        environment="testing",
        debug=True,
        database_url="sqlite+aiosqlite:///:memory:",
        bug_mode=True,
    )
    app = create_app(settings=buggy_settings)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Step 1: Login Alice
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "AlicePassword123!"},
        )
        assert login_resp.status_code == 200
        token = login_resp.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Step 2: Browse catalog
        await client.get("/api/v1/products", headers=headers)

        # Step 3: Initialize Cart
        await client.post("/api/v1/cart", headers=headers)

        # Step 4: Add Product 1 (Keyboard ₹1000)
        await client.post(
            "/api/v1/cart/items",
            json={"product_id": 1, "quantity": 1},
            headers=headers,
        )

        # Step 5: Add Product 4 (Mousepad ₹200)
        await client.post(
            "/api/v1/cart/items",
            json={"product_id": 4, "quantity": 1},
            headers=headers,
        )

        # Step 6: Inspect Cart
        await client.get("/api/v1/cart", headers=headers)

        # Step 7: Validate Coupon FLAT200
        await client.post(
            "/api/v1/coupons/validate",
            json={"code": "FLAT200", "subtotal": "1200.00"},
            headers=headers,
        )

        # Step 8: Apply Coupon FLAT200
        await client.post(
            "/api/v1/cart/apply-coupon",
            json={"code": "FLAT200"},
            headers=headers,
        )

        # Step 9: Checkout MUST FAIL with HTTP 500 due to BUG-001!
        checkout_resp = await client.post("/api/v1/checkout", headers=headers)
        assert checkout_resp.status_code == 500
        detail = checkout_resp.json()["detail"]
        if isinstance(detail, dict):
            assert detail["error_code"] == "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL"
            assert detail["discount_amount"] == "2400.00"
            assert detail["subtotal"] == "1200.00"
            assert detail["violated_invariant"] == "discount_amount <= subtotal"
            detail_str = detail.get("message", "")
        else:
            detail_str = detail
        assert "Internal invoice calculation failure" in detail_str
        assert "exceeds cart subtotal" in detail_str


@pytest.mark.asyncio
async def test_passing_lookalike_in_bug_mode(test_engine):
    """Verify that removing the coupon step allows the workflow to succeed in bug mode."""
    get_settings.cache_clear()
    buggy_settings = DemoShopSettings(
        app_name="DemoShop Buggy Benchmark",
        environment="testing",
        debug=True,
        database_url="sqlite+aiosqlite:///:memory:",
        bug_mode=True,
    )
    app = create_app(settings=buggy_settings)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Step 1: Login Alice
        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"email": "alice@example.com", "password": "AlicePassword123!"},
        )
        token = login_resp.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Step 3: Initialize Cart
        await client.post("/api/v1/cart", headers=headers)

        # Step 4: Add Product 1 (Keyboard ₹1000)
        await client.post(
            "/api/v1/cart/items",
            json={"product_id": 1, "quantity": 1},
            headers=headers,
        )

        # Step 9: Checkout WITHOUT applying coupon
        # In bug_mode=True, since coupon was not applied, bug is not triggered!
        checkout_resp = await client.post("/api/v1/checkout", headers=headers)
        assert checkout_resp.status_code == 201
        order_data = checkout_resp.json()["data"]
        assert float(order_data["subtotal"]) == 1000.00
        assert float(order_data["total_amount"]) == 1050.00
