"""
Auto-generated Regression Test by ReplaySmith
=============================================
Workflow ID:             0e2cd796-4f4c-412b-a48a-c09c880e8205
Target Failure Hash H*:  a84ce9d4b97a3bdea41f03c17fd2320229818001073e36b5a73150ab2637d227
Test ID:                 test-65c0eae42a
Generated Steps:         5
Planned Assertions:      43

Scenario Description:
Regression test for workflow '0e2cd796-4f4c-412b-a48a-c09c880e8205' under defect fingerprint a84ce9d4b97a... Evaluates 5 interaction steps across 43 behavioral assertions.
"""
import asyncio
import os
from typing import Any
import httpx
import pytest

pytest_plugins = ["pytest_asyncio"]


def _require_credential(var_name: str, fallback_var: str | None = None) -> str:
    """Safely obtain required credential from environment, failing immediately if unset."""
    val = os.environ.get(var_name) or (os.environ.get(fallback_var) if fallback_var else None)
    if not val:
        fb_msg = f" or '{fallback_var}'" if fallback_var else ""
        raise RuntimeError(
            f"Configuration error: Missing required environment variable '{var_name}'{fb_msg}. "
            f"Please set the credential in the execution environment."
        )
    return val
TARGET_BASE_URL = os.environ.get("TARGET_BASE_URL", "http://127.0.0.1:8031").rstrip("/")
TARGET_RESET_ENDPOINT = os.environ.get("TARGET_RESET_ENDPOINT", "/api/v1/admin/reset")
TARGET_AUTH_ENDPOINT = os.environ.get("TARGET_AUTH_ENDPOINT", "/api/v1/auth/login")
TARGET_ADMIN_EMAIL = os.environ.get("TARGET_ADMIN_EMAIL", os.environ.get("DEMOSHOP_ADMIN_EMAIL", "admin@demoshop.internal"))
TARGET_ADMIN_PASSWORD = os.environ.get("TARGET_ADMIN_PASSWORD", os.environ.get("DEMOSHOP_ADMIN_PASSWORD"))


@pytest.fixture(autouse=True)
def reset_target_state():
    """Ensure a clean database state before each regression test execution."""
    async def _do_reset():
        reset_ok = False
        if TARGET_ADMIN_PASSWORD:
            async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=10.0) as client:
                try:
                    admin_resp = await client.post(
                        TARGET_AUTH_ENDPOINT,
                        json={"email": TARGET_ADMIN_EMAIL, "password": TARGET_ADMIN_PASSWORD},
                    )
                    if admin_resp.status_code == 200:
                        resp_json = admin_resp.json()
                        data_obj = resp_json.get("data", resp_json) if isinstance(resp_json, dict) else {}
                        token = data_obj.get("access_token")
                        if token:
                            reset_resp = await client.post(
                                TARGET_RESET_ENDPOINT,
                                headers={"Authorization": f"Bearer {token}"},
                            )
                            if reset_resp.status_code == 200:
                                reset_ok = True
                except Exception:
                    pass

        if not reset_ok:
            # In-process fallback if target reset hook is available
            try:
                from demo_shop.seed import reset_and_seed_database
                await reset_and_seed_database()
            except Exception:
                pass

    asyncio.run(_do_reset())
    yield


@pytest.fixture
async def api_client():
    """Async HTTP client configured for isolated target execution."""
    async with httpx.AsyncClient(base_url=TARGET_BASE_URL, timeout=30.0) as client:
        yield client
@pytest.mark.asyncio
async def test_regression_0e2cd796_4f4c_412b_a48a_c09c880e8205(api_client: httpx.AsyncClient):
    """
    Regression test validating business invariants and error prevention.
    Expected: FAIL on buggy variant, PASS on fixed variant.
    """
    # Execution context for dynamic variable propagation and rebinding
    context: dict[str, Any] = {}

    # Step 0: Interaction 2e563bd8-fbfb-4ca1-9157-7ae23c4bf656 (STEP)
    # Endpoint: POST /api/v1/auth/login
    headers_0 = {"Content-Type": "application/json"}
    payload_0 = {
        "email": "alice@example.com",
        "password": _require_credential("DEMOSHOP_PASSWORD", "TEST_PASSWORD")
    }
    resp_0 = await api_client.request(
        method="POST",
        url="/api/v1/auth/login",
        headers=headers_0,
        params={},
        json=payload_0 if payload_0 is not None else None,
    )
    try:
        raw_json_0 = resp_0.json()
        if isinstance(raw_json_0, dict):
            if 'data' in raw_json_0 and isinstance(raw_json_0['data'], dict):
                data_0 = raw_json_0['data']
            elif 'detail' in raw_json_0 and isinstance(raw_json_0['detail'], dict):
                data_0 = raw_json_0['detail']
            else:
                data_0 = raw_json_0
        else:
            data_0 = {}
    except Exception:
        raw_json_0 = {}
        data_0 = {}
    if isinstance(data_0, dict) and 'access_token' in data_0:
        context['auth_token'] = data_0['access_token']
    elif isinstance(raw_json_0, dict) and 'access_token' in raw_json_0:
        context['auth_token'] = raw_json_0['access_token']
    # Assertions for Step 0
    assert 'access_token' in data_0, (
        f"Assertion failed: Response JSON contains required field 'access_token'.. "
        f"HTTP {resp_0.status_code}: {resp_0.text}"
    )
    assert 'token_type' in data_0, (
        f"Assertion failed: Response JSON contains required field 'token_type'.. "
        f"HTTP {resp_0.status_code}: {resp_0.text}"
    )
    assert 'user' in data_0, (
        f"Assertion failed: Response JSON contains required field 'user'.. "
        f"HTTP {resp_0.status_code}: {resp_0.text}"
    )
    assert resp_0.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/auth/login.. "
        f"HTTP {resp_0.status_code}: {resp_0.text}"
    )

    # Step 1: Interaction e6a582fc-e373-4f13-b92d-26906d521681 (STEP)
    # Endpoint: POST /api/v1/cart/items
    headers_1 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_1.keys()):
            if _h.lower() == 'authorization':
                del headers_1[_h]
        headers_1['Authorization'] = f"Bearer {context['auth_token']}"
    payload_1 = {
        "product_id": 2,
        "quantity": 14
    }
    resp_1 = await api_client.request(
        method="POST",
        url="/api/v1/cart/items",
        headers=headers_1,
        params={},
        json=payload_1 if payload_1 is not None else None,
    )
    try:
        raw_json_1 = resp_1.json()
        if isinstance(raw_json_1, dict):
            if 'data' in raw_json_1 and isinstance(raw_json_1['data'], dict):
                data_1 = raw_json_1['data']
            elif 'detail' in raw_json_1 and isinstance(raw_json_1['detail'], dict):
                data_1 = raw_json_1['detail']
            else:
                data_1 = raw_json_1
        else:
            data_1 = {}
    except Exception:
        raw_json_1 = {}
        data_1 = {}
    # Assertions for Step 1
    assert 'id' in data_1, (
        f"Assertion failed: Response JSON contains required field 'id'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'user_id' in data_1, (
        f"Assertion failed: Response JSON contains required field 'user_id'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'status' in data_1, (
        f"Assertion failed: Response JSON contains required field 'status'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'applied_coupon_code' in data_1, (
        f"Assertion failed: Response JSON contains required field 'applied_coupon_code'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'shipping_method' in data_1, (
        f"Assertion failed: Response JSON contains required field 'shipping_method'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'loyalty_points_redeemed' in data_1, (
        f"Assertion failed: Response JSON contains required field 'loyalty_points_redeemed'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'items' in data_1, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'item_count' in data_1, (
        f"Assertion failed: Response JSON contains required field 'item_count'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'subtotal' in data_1, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'created_at' in data_1, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert 'updated_at' in data_1, (
        f"Assertion failed: Response JSON contains required field 'updated_at'.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )
    assert resp_1.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/cart/items.. "
        f"HTTP {resp_1.status_code}: {resp_1.text}"
    )

    # Step 2: Interaction 09eba5a9-cb23-4ece-a478-b6f073953697 (STEP)
    # Endpoint: POST /api/v1/checkout
    headers_2 = {"Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_2.keys()):
            if _h.lower() == 'authorization':
                del headers_2[_h]
        headers_2['Authorization'] = f"Bearer {context['auth_token']}"
    payload_2 = None
    resp_2 = await api_client.request(
        method="POST",
        url="/api/v1/checkout",
        headers=headers_2,
        params={},
        json=payload_2 if payload_2 is not None else None,
    )
    try:
        raw_json_2 = resp_2.json()
        if isinstance(raw_json_2, dict):
            if 'data' in raw_json_2 and isinstance(raw_json_2['data'], dict):
                data_2 = raw_json_2['data']
            elif 'detail' in raw_json_2 and isinstance(raw_json_2['detail'], dict):
                data_2 = raw_json_2['detail']
            else:
                data_2 = raw_json_2
        else:
            data_2 = {}
    except Exception:
        raw_json_2 = {}
        data_2 = {}
    # Assertions for Step 2
    assert 'id' in data_2, (
        f"Assertion failed: Response JSON contains required field 'id'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'user_id' in data_2, (
        f"Assertion failed: Response JSON contains required field 'user_id'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'order_status' in data_2, (
        f"Assertion failed: Response JSON contains required field 'order_status'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'subtotal' in data_2, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'discount_amount' in data_2, (
        f"Assertion failed: Response JSON contains required field 'discount_amount'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'tax_amount' in data_2, (
        f"Assertion failed: Response JSON contains required field 'tax_amount'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'total_amount' in data_2, (
        f"Assertion failed: Response JSON contains required field 'total_amount'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'shipping_amount' in data_2, (
        f"Assertion failed: Response JSON contains required field 'shipping_amount'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'loyalty_amount' in data_2, (
        f"Assertion failed: Response JSON contains required field 'loyalty_amount'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'coupon_code' in data_2, (
        f"Assertion failed: Response JSON contains required field 'coupon_code'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'items' in data_2, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'created_at' in data_2, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert resp_2.status_code == 201, (
        f"Assertion failed: Expected successful HTTP status 201 on /api/v1/checkout.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )

    # Step 3: Interaction eb73388c-6c3c-46f3-8f33-2e20f8d611d8 (STEP)
    # Endpoint: POST /api/v1/orders/1/cancel
    headers_3 = {"Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_3.keys()):
            if _h.lower() == 'authorization':
                del headers_3[_h]
        headers_3['Authorization'] = f"Bearer {context['auth_token']}"
    payload_3 = None
    resp_3 = await api_client.request(
        method="POST",
        url="/api/v1/orders/1/cancel",
        headers=headers_3,
        params={},
        json=payload_3 if payload_3 is not None else None,
    )
    try:
        raw_json_3 = resp_3.json()
        if isinstance(raw_json_3, dict):
            if 'data' in raw_json_3 and isinstance(raw_json_3['data'], dict):
                data_3 = raw_json_3['data']
            elif 'detail' in raw_json_3 and isinstance(raw_json_3['detail'], dict):
                data_3 = raw_json_3['detail']
            else:
                data_3 = raw_json_3
        else:
            data_3 = {}
    except Exception:
        raw_json_3 = {}
        data_3 = {}
    # Assertions for Step 3
    assert 'id' in data_3, (
        f"Assertion failed: Response JSON contains required field 'id'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'user_id' in data_3, (
        f"Assertion failed: Response JSON contains required field 'user_id'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'order_status' in data_3, (
        f"Assertion failed: Response JSON contains required field 'order_status'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'subtotal' in data_3, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'discount_amount' in data_3, (
        f"Assertion failed: Response JSON contains required field 'discount_amount'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'tax_amount' in data_3, (
        f"Assertion failed: Response JSON contains required field 'tax_amount'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'total_amount' in data_3, (
        f"Assertion failed: Response JSON contains required field 'total_amount'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'shipping_amount' in data_3, (
        f"Assertion failed: Response JSON contains required field 'shipping_amount'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'loyalty_amount' in data_3, (
        f"Assertion failed: Response JSON contains required field 'loyalty_amount'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'coupon_code' in data_3, (
        f"Assertion failed: Response JSON contains required field 'coupon_code'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'items' in data_3, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'created_at' in data_3, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert resp_3.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/orders/1/cancel.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )

    # Step 4: Interaction eb356a9f-134b-4174-91ce-0cd8605fabc8 (STEP)
    # Endpoint: POST /api/v1/cart/items
    headers_4 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_4.keys()):
            if _h.lower() == 'authorization':
                del headers_4[_h]
        headers_4['Authorization'] = f"Bearer {context['auth_token']}"
    payload_4 = {
        "product_id": 2,
        "quantity": 45
    }
    resp_4 = await api_client.request(
        method="POST",
        url="/api/v1/cart/items",
        headers=headers_4,
        params={},
        json=payload_4 if payload_4 is not None else None,
    )
    try:
        raw_json_4 = resp_4.json()
        if isinstance(raw_json_4, dict):
            if 'data' in raw_json_4 and isinstance(raw_json_4['data'], dict):
                data_4 = raw_json_4['data']
            elif 'detail' in raw_json_4 and isinstance(raw_json_4['detail'], dict):
                data_4 = raw_json_4['detail']
            else:
                data_4 = raw_json_4
        else:
            data_4 = {}
    except Exception:
        raw_json_4 = {}
        data_4 = {}
    # Assertions for Step 4
    assert not (resp_4.status_code == 400 and "Insufficient stock for 'Ergonomic Optical Mouse'. Requested 45, available 37." in resp_4.text), (
        f"Assertion failed: The reported failure (HTTP 400) must not recur on /api/v1/cart/items.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
