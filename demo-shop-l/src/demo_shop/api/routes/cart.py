"""Shopping cart routes."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from demo_shop.api.dependencies import get_current_user, get_session_id
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.schemas.cart import CartItemAddRequest, CartItemUpdateRequest, CartResponse
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.coupon import ApplyCouponRequest
from demo_shop.services.cart_service import CartService
from demo_shop.services.coupon_service import CouponService

router = APIRouter(prefix="/cart", tags=["Shopping Cart"])


@router.post(
    "",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Create or Retrieve Active Cart",
)
async def get_or_create_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Retrieve existing active shopping cart or create a new one."""
    service = CartService(db)
    cart = await service.get_user_cart(current_user.id)
    return APIResponse(
        status="success",
        message="Active cart retrieved.",
        data=cart,
    )


@router.get(
    "",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Current User Cart",
)
async def get_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Inspect current shopping cart contents and subtotal."""
    service = CartService(db)
    cart = await service.get_user_cart(current_user.id)
    return APIResponse(
        status="success",
        message="Cart retrieved.",
        data=cart,
    )


@router.post(
    "/items",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Add Product Item to Cart",
)
async def add_item(
    req: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    sid: Optional[str] = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Add a product with quantity to the user's cart."""
    service = CartService(db)
    cart = await service.add_item_to_cart(current_user.id, req.product_id, req.quantity, session_id=sid)
    return APIResponse(
        status="success",
        message="Item added to cart.",
        data=cart,
    )


@router.patch(
    "/items/{item_id}",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Update Cart Item Quantity",
)
async def update_item_quantity(
    item_id: int,
    req: CartItemUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Update line item quantity."""
    service = CartService(db)
    cart = await service.update_item_quantity(current_user.id, item_id, req.quantity)
    return APIResponse(
        status="success",
        message="Cart item quantity updated.",
        data=cart,
    )


@router.delete(
    "/items/{item_id}",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Remove Item from Cart",
)
async def remove_item(
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Delete line item from shopping cart."""
    service = CartService(db)
    cart = await service.remove_item_from_cart(current_user.id, item_id)
    return APIResponse(
        status="success",
        message="Item removed from cart.",
        data=cart,
    )


@router.post(
    "/apply-coupon",
    response_model=APIResponse[CartResponse],
    status_code=status.HTTP_200_OK,
    summary="Apply Coupon to Active Cart",
)
async def apply_coupon(
    req: ApplyCouponRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CartResponse]:
    """Validate and apply promotional coupon code to the user's active shopping cart."""
    service = CouponService(db)
    updated_cart = await service.apply_coupon_to_cart(current_user.id, req.code)
    return APIResponse(
        status="success",
        message=f"Coupon '{req.code}' applied to cart successfully.",
        data=updated_cart,
    )
