"""DemoShop Pydantic schemas."""

from demo_shop.schemas.auth import TokenResponse, UserLoginRequest, UserRegisterRequest, UserResponse
from demo_shop.schemas.cart import (
    CartItemAddRequest,
    CartItemResponse,
    CartItemUpdateRequest,
    CartResponse,
)
from demo_shop.schemas.common import APIResponse, ErrorResponse
from demo_shop.schemas.coupon import (
    ApplyCouponRequest,
    CouponResponse,
    CouponValidateRequest,
    CouponValidationResponse,
)
from demo_shop.schemas.order import CheckoutResponse, OrderItemResponse, OrderResponse
from demo_shop.schemas.product import ProductCreateRequest, ProductResponse, ProductUpdateRequest

__all__ = [
    "APIResponse",
    "ErrorResponse",
    "UserRegisterRequest",
    "UserLoginRequest",
    "UserResponse",
    "TokenResponse",
    "ProductCreateRequest",
    "ProductUpdateRequest",
    "ProductResponse",
    "CartItemAddRequest",
    "CartItemUpdateRequest",
    "CartItemResponse",
    "CartResponse",
    "CouponValidateRequest",
    "ApplyCouponRequest",
    "CouponResponse",
    "CouponValidationResponse",
    "OrderItemResponse",
    "OrderResponse",
    "CheckoutResponse",
]
