"""
Auto-generated Regression Test by ReplaySmith
=============================================
Workflow ID:             b910944c-1ea0-477e-9b6e-d880a7dc9058
Target Failure Hash H*:  727637bef3946fee7dd6c9b11ffc54bac6c26b8723223c08b32b6584cb6cc223
Test ID:                 test-046e29840a
Generated Steps:         7
Planned Assertions:      65

Scenario Description:
Regression test for workflow 'b910944c-1ea0-477e-9b6e-d880a7dc9058' under defect fingerprint 727637bef394... Evaluates 7 interaction steps across 65 behavioral assertions.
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
async def test_regression_b910944c_1ea0_477e_9b6e_d880a7dc9058(api_client: httpx.AsyncClient):
    """
    Regression test validating business invariants and error prevention.
    Expected: FAIL on buggy variant, PASS on fixed variant.
    """
    # Execution context for dynamic variable propagation and rebinding
    context: dict[str, Any] = {}

    # Step 0: Interaction 5d4f24ce-bdf9-4a8b-bc03-a7eda45c34dc (STEP)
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

    # Step 1: Interaction c649dec7-6f13-4408-9080-08a00ff362e3 (STEP)
    # Endpoint: POST /api/v1/cart/items
    headers_1 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_1.keys()):
            if _h.lower() == 'authorization':
                del headers_1[_h]
        headers_1['Authorization'] = f"Bearer {context['auth_token']}"
    payload_1 = {
        "product_id": 1,
        "quantity": 1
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

    # Step 2: Interaction f63d0a64-58c6-4f5f-9859-db92cdc20db7 (STEP)
    # Endpoint: POST /api/v1/cart/items
    headers_2 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_2.keys()):
            if _h.lower() == 'authorization':
                del headers_2[_h]
        headers_2['Authorization'] = f"Bearer {context['auth_token']}"
    payload_2 = {
        "product_id": 2,
        "quantity": 1
    }
    resp_2 = await api_client.request(
        method="POST",
        url="/api/v1/cart/items",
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
    assert 'status' in data_2, (
        f"Assertion failed: Response JSON contains required field 'status'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'applied_coupon_code' in data_2, (
        f"Assertion failed: Response JSON contains required field 'applied_coupon_code'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'shipping_method' in data_2, (
        f"Assertion failed: Response JSON contains required field 'shipping_method'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'loyalty_points_redeemed' in data_2, (
        f"Assertion failed: Response JSON contains required field 'loyalty_points_redeemed'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'items' in data_2, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'item_count' in data_2, (
        f"Assertion failed: Response JSON contains required field 'item_count'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'subtotal' in data_2, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'created_at' in data_2, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert 'updated_at' in data_2, (
        f"Assertion failed: Response JSON contains required field 'updated_at'.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )
    assert resp_2.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/cart/items.. "
        f"HTTP {resp_2.status_code}: {resp_2.text}"
    )

    # Step 3: Interaction 3d455e05-d709-4fe7-a7ba-ae9c78fa3c8d (STEP)
    # Endpoint: POST /api/v1/cart/apply-coupon
    headers_3 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_3.keys()):
            if _h.lower() == 'authorization':
                del headers_3[_h]
        headers_3['Authorization'] = f"Bearer {context['auth_token']}"
    payload_3 = {
        "code": "FLAT200"
    }
    resp_3 = await api_client.request(
        method="POST",
        url="/api/v1/cart/apply-coupon",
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
    assert 'status' in data_3, (
        f"Assertion failed: Response JSON contains required field 'status'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'applied_coupon_code' in data_3, (
        f"Assertion failed: Response JSON contains required field 'applied_coupon_code'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'shipping_method' in data_3, (
        f"Assertion failed: Response JSON contains required field 'shipping_method'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'loyalty_points_redeemed' in data_3, (
        f"Assertion failed: Response JSON contains required field 'loyalty_points_redeemed'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'items' in data_3, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'item_count' in data_3, (
        f"Assertion failed: Response JSON contains required field 'item_count'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'subtotal' in data_3, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'created_at' in data_3, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert 'updated_at' in data_3, (
        f"Assertion failed: Response JSON contains required field 'updated_at'.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )
    assert resp_3.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/cart/apply-coupon.. "
        f"HTTP {resp_3.status_code}: {resp_3.text}"
    )

    # Step 4: Interaction fc8351bf-b7fd-4acf-8492-a8e7a3b432d9 (STEP)
    # Endpoint: DELETE /api/v1/cart/items/1
    headers_4 = {"Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_4.keys()):
            if _h.lower() == 'authorization':
                del headers_4[_h]
        headers_4['Authorization'] = f"Bearer {context['auth_token']}"
    payload_4 = None
    resp_4 = await api_client.request(
        method="DELETE",
        url="/api/v1/cart/items/1",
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
    assert 'id' in data_4, (
        f"Assertion failed: Response JSON contains required field 'id'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'user_id' in data_4, (
        f"Assertion failed: Response JSON contains required field 'user_id'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'status' in data_4, (
        f"Assertion failed: Response JSON contains required field 'status'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'applied_coupon_code' in data_4, (
        f"Assertion failed: Response JSON contains required field 'applied_coupon_code'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'shipping_method' in data_4, (
        f"Assertion failed: Response JSON contains required field 'shipping_method'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'loyalty_points_redeemed' in data_4, (
        f"Assertion failed: Response JSON contains required field 'loyalty_points_redeemed'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'items' in data_4, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'item_count' in data_4, (
        f"Assertion failed: Response JSON contains required field 'item_count'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'subtotal' in data_4, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'created_at' in data_4, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert 'updated_at' in data_4, (
        f"Assertion failed: Response JSON contains required field 'updated_at'.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )
    assert resp_4.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/cart/items/1.. "
        f"HTTP {resp_4.status_code}: {resp_4.text}"
    )

    # Step 5: Interaction 9013bb93-fc81-4adc-bdd5-a1397e78acc1 (STEP)
    # Endpoint: POST /api/v1/cart/items
    headers_5 = {"Content-Type": "application/json", "Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_5.keys()):
            if _h.lower() == 'authorization':
                del headers_5[_h]
        headers_5['Authorization'] = f"Bearer {context['auth_token']}"
    payload_5 = {
        "product_id": 4,
        "quantity": 1
    }
    resp_5 = await api_client.request(
        method="POST",
        url="/api/v1/cart/items",
        headers=headers_5,
        params={},
        json=payload_5 if payload_5 is not None else None,
    )
    try:
        raw_json_5 = resp_5.json()
        if isinstance(raw_json_5, dict):
            if 'data' in raw_json_5 and isinstance(raw_json_5['data'], dict):
                data_5 = raw_json_5['data']
            elif 'detail' in raw_json_5 and isinstance(raw_json_5['detail'], dict):
                data_5 = raw_json_5['detail']
            else:
                data_5 = raw_json_5
        else:
            data_5 = {}
    except Exception:
        raw_json_5 = {}
        data_5 = {}
    # Assertions for Step 5
    assert 'id' in data_5, (
        f"Assertion failed: Response JSON contains required field 'id'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'user_id' in data_5, (
        f"Assertion failed: Response JSON contains required field 'user_id'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'status' in data_5, (
        f"Assertion failed: Response JSON contains required field 'status'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'applied_coupon_code' in data_5, (
        f"Assertion failed: Response JSON contains required field 'applied_coupon_code'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'shipping_method' in data_5, (
        f"Assertion failed: Response JSON contains required field 'shipping_method'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'loyalty_points_redeemed' in data_5, (
        f"Assertion failed: Response JSON contains required field 'loyalty_points_redeemed'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'items' in data_5, (
        f"Assertion failed: Response JSON contains required field 'items'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'item_count' in data_5, (
        f"Assertion failed: Response JSON contains required field 'item_count'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'subtotal' in data_5, (
        f"Assertion failed: Response JSON contains required field 'subtotal'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'created_at' in data_5, (
        f"Assertion failed: Response JSON contains required field 'created_at'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert 'updated_at' in data_5, (
        f"Assertion failed: Response JSON contains required field 'updated_at'.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )
    assert resp_5.status_code == 200, (
        f"Assertion failed: Expected successful HTTP status 200 on /api/v1/cart/items.. "
        f"HTTP {resp_5.status_code}: {resp_5.text}"
    )

    # Step 6: Interaction c592e717-d336-4db7-bf1b-6726b72cf0f2 (STEP)
    # Endpoint: POST /api/v1/checkout
    headers_6 = {"Authorization": "Bearer {auth_token}"}
    if 'auth_token' in context:
        for _h in list(headers_6.keys()):
            if _h.lower() == 'authorization':
                del headers_6[_h]
        headers_6['Authorization'] = f"Bearer {context['auth_token']}"
    payload_6 = None
    resp_6 = await api_client.request(
        method="POST",
        url="/api/v1/checkout",
        headers=headers_6,
        params={},
        json=payload_6 if payload_6 is not None else None,
    )
    try:
        raw_json_6 = resp_6.json()
        if isinstance(raw_json_6, dict):
            if 'data' in raw_json_6 and isinstance(raw_json_6['data'], dict):
                data_6 = raw_json_6['data']
            elif 'detail' in raw_json_6 and isinstance(raw_json_6['detail'], dict):
                data_6 = raw_json_6['detail']
            else:
                data_6 = raw_json_6
        else:
            data_6 = {}
    except Exception:
        raw_json_6 = {}
        data_6 = {}
    # Assertions for Step 6
    assert not (resp_6.status_code == 400 and "Order subtotal 700.00 is below the minimum required amount of 1000.00 for coupon 'FLAT200'." in resp_6.text), (
        f"Assertion failed: The reported failure (HTTP 400) must not recur on /api/v1/checkout.. "
        f"HTTP {resp_6.status_code}: {resp_6.text}"
    )
