"""Domain contract fixtures for DemoShop reference application (BUG-001).

These contracts define expected business rules, schema properties, and ledger invariants
for DemoShop BUG-001 benchmark evaluation, cleanly isolated from the generic synthesis engine.
"""

from typing import Any, Dict, List

DEMOSHOP_BUG001_CONTRACTS: List[Dict[str, Any]] = [
    {
        "step_index": 0,
        "endpoint": "/api/v1/auth/login",
        "expected_status_code": 200,
        "required_response_fields": ["access_token"],
        "business_invariants": [
            "len(access_token) > 0",
        ],
        "description": "DemoShop customer authentication contract.",
    },
    {
        "step_index": 1,
        "endpoint": "/api/v1/cart/items",
        "expected_status_code": 200,
        "required_response_fields": ["items"],
        "business_invariants": [
            "len(items) > 0",
        ],
        "description": "DemoShop cart addition contract (Keyboard).",
    },
    {
        "step_index": 2,
        "endpoint": "/api/v1/cart/items",
        "expected_status_code": 200,
        "required_response_fields": ["items"],
        "business_invariants": [
            "len(items) > 0",
        ],
        "description": "DemoShop cart addition contract (Desk Mat).",
    },
    {
        "step_index": 3,
        "endpoint": "/api/v1/cart/apply-coupon",
        "expected_status_code": 200,
        "required_response_fields": ["applied_coupon_code"],
        "business_invariants": [
            "applied_coupon_code is not None",
            "applied_coupon_code == 'FLAT200'",
        ],
        "description": "DemoShop coupon binding contract.",
    },
    {
        "step_index": 4,
        "endpoint": "/api/v1/checkout",
        "expected_status_code": 201,
        "required_response_fields": [
            "id",
            "subtotal",
            "discount_amount",
            "tax_amount",
            "total_amount",
        ],
        "business_invariants": [
            "discount_amount <= subtotal",
            "discount_amount >= 0.00",
            "total_amount == round((subtotal - discount_amount) + tax_amount, 2)",
            "discount_amount == 200.0",
            "subtotal == 1200.0",
            "tax_amount == 50.0",
            "total_amount == 1050.0",
            "id is not None",
        ],
        "description": "DemoShop checkout ledger and order persistence invariants.",
    },
]

