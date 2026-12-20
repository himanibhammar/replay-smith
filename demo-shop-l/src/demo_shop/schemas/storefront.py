"""Request and response bodies for delivery, loyalty, returns, sessions and reports."""

from decimal import Decimal
from typing import Dict, Optional
from pydantic import BaseModel, Field


class ShippingSelectRequest(BaseModel):
    method: Optional[str] = Field(default=None, description="pickup, standard or express; null clears the choice.")


class ShippingQuoteResponse(BaseModel):
    selected: Optional[str] = None
    options: Dict[str, str]


class LoyaltyRedeemRequest(BaseModel):
    points: int = Field(ge=0, description="Points to redeem on the active cart; 0 clears the redemption.")


class LoyaltyBalanceResponse(BaseModel):
    balance: int
    redeemed_on_cart: int
    value_per_point: Decimal


class ReturnCreateRequest(BaseModel):
    order_id: int
    product_id: int
    quantity: int = Field(gt=0)


class ReturnResponse(BaseModel):
    id: int
    order_id: int
    product_id: int
    quantity: int
    refund_amount: Decimal
    status: str

    model_config = {"from_attributes": True}


class StockAdjustRequest(BaseModel):
    delta: int
    reason: str = Field(default="manual", max_length=60)


class TokenRefreshResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
