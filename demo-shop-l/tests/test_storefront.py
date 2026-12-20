"""Delivery, loyalty, returns, sessions, stock reservation and pricing behaviour of the extended storefront."""

from decimal import Decimal
from typing import Dict, Optional
import pytest
from httpx import AsyncClient

KEYBOARD, MOUSE, MONITOR, DESKMAT, LAPTOP = 1, 2, 3, 4, 5


async def login(client: AsyncClient, email: str, password: str) -> Dict[str, str]:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


async def bob(client: AsyncClient) -> Dict[str, str]:
    return await login(client, "bob@example.com", "BobPassword123!")


async def add(client: AsyncClient, headers: dict, product_id: int, quantity: int = 1) -> dict:
    resp = await client.post("/api/v1/cart/items", json={"product_id": product_id, "quantity": quantity}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


async def new_product(client: AsyncClient, admin: dict, name: str, price: str, stock: int = 50) -> int:
    resp = await client.post("/api/v1/products", json={"name": name, "price": price, "stock_quantity": stock}, headers=admin)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["id"]


async def stock(client: AsyncClient, product_id: int) -> int:
    resp = await client.get(f"/api/v1/products/{product_id}")
    return resp.json()["data"]["stock_quantity"]


# ---------------------------------------------------------------- delivery
@pytest.mark.asyncio
async def test_shipping_options_and_free_standard_above_threshold(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, MOUSE, 1)
    quote = (await async_client.get("/api/v1/shipping/quote", headers=user_auth_headers)).json()["data"]
    assert quote["options"] == {"pickup": "0.00", "standard": "99.00", "express": "249.00"}
    await add(async_client, user_auth_headers, MONITOR, 1)
    quote = (await async_client.get("/api/v1/shipping/quote", headers=user_auth_headers)).json()["data"]
    assert quote["options"]["standard"] == "0.00" and quote["options"]["express"] == "249.00"


@pytest.mark.asyncio
async def test_selected_delivery_is_charged_at_checkout(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    resp = await async_client.put("/api/v1/cart/shipping", json={"method": "express"}, headers=user_auth_headers)
    assert resp.status_code == 200 and resp.json()["data"]["selected"] == "express"
    order = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    assert Decimal(order["shipping_amount"]) == Decimal("249.00")
    assert Decimal(order["total_amount"]) == Decimal("1050.00") + Decimal("249.00")


@pytest.mark.asyncio
async def test_unknown_delivery_method_is_rejected(async_client, user_auth_headers):
    resp = await async_client.put("/api/v1/cart/shipping", json={"method": "drone"}, headers=user_auth_headers)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_extra_quantity_adds_a_delivery_surcharge(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, DESKMAT, 6)
    quote = (await async_client.get("/api/v1/shipping/quote", headers=user_auth_headers)).json()["data"]
    assert quote["options"]["standard"] == "139.00" and quote["options"]["express"] == "339.00"


# ---------------------------------------------------------------- loyalty
@pytest.mark.asyncio
async def test_points_are_earned_and_redeemed(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    order = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    assert Decimal(order["total_amount"]) == Decimal("1050.00")
    balance = (await async_client.get("/api/v1/loyalty", headers=user_auth_headers)).json()["data"]
    assert balance["balance"] == 50                      # 10 hundreds x 5 points
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    resp = await async_client.post("/api/v1/loyalty/redeem", json={"points": 40}, headers=user_auth_headers)
    assert resp.status_code == 200
    order2 = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    assert Decimal(order2["loyalty_amount"]) == Decimal("20.00")
    assert Decimal(order2["total_amount"]) == Decimal("980.00") + Decimal("49.00")


@pytest.mark.asyncio
async def test_redeeming_more_points_than_owned_is_rejected(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    resp = await async_client.post("/api/v1/loyalty/redeem", json={"points": 10}, headers=user_auth_headers)
    assert resp.status_code == 400


# ---------------------------------------------------------------- returns, reports, audit, stock adjustment
@pytest.mark.asyncio
async def test_return_refunds_net_of_discount_and_restocks(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    await add(async_client, user_auth_headers, MOUSE, 2)
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    order = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    before = await stock(async_client, MOUSE)
    resp = await async_client.post("/api/v1/returns", json={"order_id": order["id"], "product_id": MOUSE, "quantity": 1}, headers=user_auth_headers)
    assert resp.status_code == 201
    assert Decimal(resp.json()["data"]["refund_amount"]) == Decimal("450.00")      # paid ratio (2000 - 200) / 2000 = 0.9 on a 500.00 unit
    assert await stock(async_client, MOUSE) == before + 1


@pytest.mark.asyncio
async def test_return_cannot_exceed_purchased_quantity_or_cross_users(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, MOUSE, 1)
    order = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    over = await async_client.post("/api/v1/returns", json={"order_id": order["id"], "product_id": MOUSE, "quantity": 2}, headers=user_auth_headers)
    assert over.status_code == 400
    other = await bob(async_client)
    foreign = await async_client.post("/api/v1/returns", json={"order_id": order["id"], "product_id": MOUSE, "quantity": 1}, headers=other)
    assert foreign.status_code == 403


@pytest.mark.asyncio
async def test_sales_report_audit_and_stock_adjustment(async_client, user_auth_headers, admin_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    report = (await async_client.get("/api/v1/admin/reports/sales", headers=admin_auth_headers)).json()["data"]
    assert report["orders"] == "1" and report["total"] == "1050.00" and report["top_products"][0]["product_id"] == KEYBOARD
    audit = (await async_client.get("/api/v1/admin/audit", headers=admin_auth_headers)).json()["data"]
    assert audit[0]["action"] == "checkout.completed"
    adj = await async_client.post(f"/api/v1/admin/inventory/{MOUSE}/adjust", json={"delta": -5, "reason": "damaged"}, headers=admin_auth_headers)
    assert adj.status_code == 200 and adj.json()["data"]["stock_quantity"] == 45
    too_far = await async_client.post(f"/api/v1/admin/inventory/{MOUSE}/adjust", json={"delta": -500}, headers=admin_auth_headers)
    assert too_far.status_code == 400


@pytest.mark.asyncio
async def test_reports_require_an_administrator(async_client, user_auth_headers):
    assert (await async_client.get("/api/v1/admin/reports/sales", headers=user_auth_headers)).status_code == 403


# ---------------------------------------------------------------- sessions
@pytest.mark.asyncio
async def test_refresh_moves_the_cart_to_the_new_session(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    refreshed = await async_client.post("/api/v1/auth/refresh", headers=user_auth_headers)
    assert refreshed.status_code == 200
    new_headers = {"Authorization": f"Bearer {refreshed.json()['data']['access_token']}"}
    order = await async_client.post("/api/v1/checkout", headers=new_headers)
    assert order.status_code == 201


@pytest.mark.asyncio
async def test_refresh_keeps_a_cart_that_has_a_coupon(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    await add(async_client, user_auth_headers, MOUSE, 1)
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    refreshed = await async_client.post("/api/v1/auth/refresh", headers=user_auth_headers)
    new_headers = {"Authorization": f"Bearer {refreshed.json()['data']['access_token']}"}
    order = await async_client.post("/api/v1/checkout", headers=new_headers)
    assert order.status_code == 201 and Decimal(order.json()["data"]["discount_amount"]) == Decimal("200.00")


@pytest.mark.asyncio
async def test_a_rotated_session_cannot_be_refreshed_twice(async_client, user_auth_headers):
    first = await async_client.post("/api/v1/auth/refresh", headers=user_auth_headers)
    assert first.status_code == 200
    again = await async_client.post("/api/v1/auth/refresh", headers=user_auth_headers)
    assert again.status_code == 401


# ---------------------------------------------------------------- stock reservation
@pytest.mark.asyncio
async def test_declined_payment_returns_the_reserved_stock(async_client):
    headers = await bob(async_client)                                       # credit limit 3000
    await add(async_client, headers, LAPTOP, 1)
    declined = await async_client.post("/api/v1/checkout", headers=headers)
    assert declined.status_code == 402
    assert await stock(async_client, LAPTOP) == 1
    other = await login(async_client, "alice@example.com", "AlicePassword123!")      # the unit is available to another customer again
    assert (await async_client.post("/api/v1/cart/items", json={"product_id": LAPTOP, "quantity": 1}, headers=other)).status_code == 200


@pytest.mark.asyncio
async def test_successful_checkout_commits_the_stock(async_client, user_auth_headers):
    before = await stock(async_client, MOUSE)
    await add(async_client, user_auth_headers, MOUSE, 3)
    assert (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).status_code == 201
    assert await stock(async_client, MOUSE) == before - 3


# ---------------------------------------------------------------- coupon re-check after cart edits
@pytest.mark.asyncio
async def test_removing_items_drops_a_coupon_that_no_longer_qualifies(async_client, user_auth_headers):
    cart = await add(async_client, user_auth_headers, KEYBOARD, 1)
    cart = await add(async_client, user_auth_headers, MOUSE, 1)
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    keyboard_item = next(i["id"] for i in cart["items"] if i["product_id"] == KEYBOARD)
    resp = await async_client.delete(f"/api/v1/cart/items/{keyboard_item}", headers=user_auth_headers)
    assert resp.status_code == 200 and resp.json()["data"]["applied_coupon_code"] is None
    order = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert order.status_code == 201 and Decimal(order.json()["data"]["discount_amount"]) == Decimal("0.00")


@pytest.mark.asyncio
async def test_a_coupon_that_still_qualifies_survives_the_edit(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    cart = await add(async_client, user_auth_headers, MOUSE, 2)
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    mouse_item = next(i["id"] for i in cart["items"] if i["product_id"] == MOUSE)
    resp = await async_client.patch(f"/api/v1/cart/items/{mouse_item}", json={"quantity": 1}, headers=user_auth_headers)
    assert resp.json()["data"]["applied_coupon_code"] == "FLAT200"


@pytest.mark.asyncio
async def test_a_cart_at_exactly_the_minimum_keeps_its_coupon(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    cart = await add(async_client, user_auth_headers, MOUSE, 1)
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    mouse_item = next(i["id"] for i in cart["items"] if i["product_id"] == MOUSE)
    resp = await async_client.delete(f"/api/v1/cart/items/{mouse_item}", headers=user_auth_headers)
    assert resp.json()["data"]["applied_coupon_code"] == "FLAT200"          # subtotal 1000 == minimum 1000


# ---------------------------------------------------------------- pricing invariants
@pytest.mark.asyncio
async def test_discount_shares_and_tax_balance_with_awkward_amounts(async_client, user_auth_headers):
    await add(async_client, user_auth_headers, KEYBOARD, 1)
    await add(async_client, user_auth_headers, DESKMAT, 1)                  # 1200 with FLAT200: shares 166.67 / 33.33
    await async_client.post("/api/v1/cart/apply-coupon", json={"code": "FLAT200"}, headers=user_auth_headers)
    order = (await async_client.post("/api/v1/checkout", headers=user_auth_headers)).json()["data"]
    assert Decimal(order["discount_amount"]) == Decimal("200.00")
    assert Decimal(order["tax_amount"]) == Decimal("50.00") and Decimal(order["total_amount"]) == Decimal("1050.00")


@pytest.mark.asyncio
async def test_line_taxes_are_reconciled_to_the_order_tax(async_client, user_auth_headers, admin_auth_headers):
    first = await new_product(async_client, admin_auth_headers, "Cable A", "10.10")
    second = await new_product(async_client, admin_auth_headers, "Cable B", "10.10")
    await add(async_client, user_auth_headers, first, 1)
    await add(async_client, user_auth_headers, second, 1)                   # per-line tax 0.505 -> 0.51 each, order tax 1.01
    order = await async_client.post("/api/v1/checkout", headers=user_auth_headers)
    assert order.status_code == 201
    data = order.json()["data"]
    assert Decimal(data["tax_amount"]) == Decimal("1.01") and Decimal(data["total_amount"]) == Decimal("21.21")


# ---------------------------------------------------------------- cancellation
async def _place(client, headers, lines):
    for product_id, quantity in lines:
        await add(client, headers, product_id, quantity)
    resp = await client.post("/api/v1/checkout", headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["id"]


@pytest.mark.asyncio
async def test_cancelling_an_order_restores_every_line(async_client, user_auth_headers):
    mouse, deskmat = await stock(async_client, MOUSE), await stock(async_client, DESKMAT)
    order_id = await _place(async_client, user_auth_headers, [(MOUSE, 2), (DESKMAT, 3)])
    assert (await stock(async_client, MOUSE), await stock(async_client, DESKMAT)) == (mouse - 2, deskmat - 3)
    resp = await async_client.post(f"/api/v1/orders/{order_id}/cancel", headers=user_auth_headers)
    assert resp.status_code == 200 and resp.json()["data"]["order_status"] == "cancelled"
    assert (await stock(async_client, MOUSE), await stock(async_client, DESKMAT)) == (mouse, deskmat)


@pytest.mark.asyncio
async def test_an_order_can_only_be_cancelled_once_and_only_by_its_owner(async_client, user_auth_headers):
    order_id = await _place(async_client, user_auth_headers, [(MOUSE, 1)])
    assert (await async_client.post(f"/api/v1/orders/{order_id}/cancel", headers=await bob(async_client))).status_code == 403
    assert (await async_client.post(f"/api/v1/orders/{order_id}/cancel", headers=user_auth_headers)).status_code == 200
    assert (await async_client.post(f"/api/v1/orders/{order_id}/cancel", headers=user_auth_headers)).status_code == 409
    assert (await async_client.post("/api/v1/orders/9999/cancel", headers=user_auth_headers)).status_code == 404
