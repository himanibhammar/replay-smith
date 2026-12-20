"""Customer order request and response schemas."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from pydantic import BaseModel


class OrderItemResponse(BaseModel):
    """Line item snapshot in a finalized customer order."""

    id: int
    product_id: int
    product_name: str
    quantity: int
    unit_price: Decimal
    total_price: Decimal

    model_config = {"from_attributes": True}


class OrderResponse(BaseModel):
    """Finalized customer order with complete invoice breakdown."""

    id: int
    user_id: int
    order_status: str
    subtotal: Decimal
    discount_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    shipping_amount: Decimal = Decimal("0.00")
    loyalty_amount: Decimal = Decimal("0.00")
    coupon_code: Optional[str] = None
    items: List[OrderItemResponse]
    created_at: datetime

    model_config = {"from_attributes": True}


class CheckoutResponse(BaseModel):
    """Result of transactional checkout process."""

    order: OrderResponse
    message: str = "Checkout completed successfully."
