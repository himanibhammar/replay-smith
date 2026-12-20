"""Product catalog request and response schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, Field


class ProductCreateRequest(BaseModel):
    """Payload for creating a new product."""

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="")
    price: Decimal = Field(gt=0, description="Product unit price.")
    stock_quantity: int = Field(ge=0, description="Available inventory stock.")


class ProductUpdateRequest(BaseModel):
    """Payload for updating product attributes."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = None
    price: Optional[Decimal] = Field(default=None, gt=0)
    stock_quantity: Optional[int] = Field(default=None, ge=0)
    is_active: Optional[bool] = None


class ProductResponse(BaseModel):
    """Public product details."""

    id: int
    name: str
    description: str
    price: Decimal
    stock_quantity: int
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
