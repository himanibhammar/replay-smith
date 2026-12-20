"""Discount coupon request and response schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, Field


class CouponValidateRequest(BaseModel):
    """Payload to check coupon validity against a tentative subtotal."""

    code: str = Field(min_length=1, max_length=50)
    subtotal: Decimal = Field(default=Decimal("0.00"), ge=0)


class ApplyCouponRequest(BaseModel):
    """Payload to bind a promotional coupon code to the active cart."""

    code: str = Field(min_length=1, max_length=50)


class CouponResponse(BaseModel):
    """Public promotional coupon details."""

    id: int
    code: str
    discount_type: str  # "percentage" or "fixed_amount"
    discount_value: Decimal
    min_purchase_amount: Decimal
    max_discount_amount: Optional[Decimal] = None
    valid_from: datetime
    valid_until: datetime
    is_active: bool

    model_config = {"from_attributes": True}


class CouponValidationResponse(BaseModel):
    """Result of coupon validation check."""

    valid: bool
    code: str
    discount_type: str
    discount_value: Decimal
    discount_amount: Decimal
    message: str
