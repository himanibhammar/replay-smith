"""Shopping cart request and response schemas."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from pydantic import BaseModel, Field


class CartItemAddRequest(BaseModel):
    """Payload to add a product item to the shopping cart."""

    product_id: int
    quantity: int = Field(default=1, gt=0, description="Quantity to add.")


class CartItemUpdateRequest(BaseModel):
    """Payload to adjust the quantity of an existing cart item."""

    quantity: int = Field(gt=0, description="Updated item quantity.")


class CartItemResponse(BaseModel):
    """Line item details inside a shopping cart."""

    id: int
    product_id: int
    product_name: str
    quantity: int
    unit_price: Decimal
    total_price: Decimal

    model_config = {"from_attributes": True}


class CartResponse(BaseModel):
    """Active shopping cart with items and computed subtotal."""

    id: int
    user_id: int
    status: str
    applied_coupon_code: Optional[str] = None
    shipping_method: Optional[str] = None
    loyalty_points_redeemed: int = 0
    items: List[CartItemResponse]
    item_count: int
    subtotal: Decimal
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
