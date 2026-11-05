"""Coupon validation and discount calculation business logic."""

from decimal import Decimal
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.coupon import Coupon
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.coupon_repo import CouponRepository
from demo_shop.schemas.cart import CartResponse
from demo_shop.schemas.coupon import CouponResponse, CouponValidationResponse
from demo_shop.services.cart_service import CartService


class CouponService:
    """Orchestrates coupon validation, discount computation, and cart application."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.coupon_repo = CouponRepository(session)
        self.cart_repo = CartRepository(session)

    async def list_active_coupons(self) -> List[CouponResponse]:
        """List currently active promotional coupons."""
        coupons = await self.coupon_repo.list_active()
        return [CouponResponse.model_validate(c) for c in coupons]

    async def get_and_validate_coupon(self, code: str, subtotal: Decimal) -> Coupon:
        """Fetch coupon by code and validate validity and minimum purchase threshold."""
        coupon = await self.coupon_repo.get_by_code(code)
        if not coupon:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Coupon code '{code}' does not exist.",
            )

        if not coupon.is_currently_valid():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Coupon code '{code}' is inactive or has expired.",
            )

        if subtotal < coupon.min_purchase_amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Order subtotal {subtotal} is below the minimum required "
                    f"amount of {coupon.min_purchase_amount} for coupon '{code}'."
                ),
            )

        return coupon

    def calculate_discount(self, coupon: Coupon, subtotal: Decimal) -> Decimal:
        """Calculate discount amount based on coupon rules."""
        if subtotal <= Decimal("0.00"):
            return Decimal("0.00")

        if coupon.discount_type == "percentage":
            discount = (subtotal * coupon.discount_value) / Decimal("100.00")
            if coupon.max_discount_amount and discount > coupon.max_discount_amount:
                discount = coupon.max_discount_amount
        elif coupon.discount_type == "fixed_amount":
            discount = min(subtotal, coupon.discount_value)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported coupon discount type: {coupon.discount_type}",
            )

        return discount.quantize(Decimal("0.01"))

    async def validate_coupon(self, code: str, subtotal: Decimal) -> CouponValidationResponse:
        """Perform validation and return calculated discount summary."""
        try:
            coupon = await self.get_and_validate_coupon(code, subtotal)
            discount = self.calculate_discount(coupon, subtotal)
            return CouponValidationResponse(
                valid=True,
                code=coupon.code,
                discount_type=coupon.discount_type,
                discount_value=coupon.discount_value,
                discount_amount=discount,
                message=f"Coupon '{coupon.code}' is valid for discount {discount}.",
            )
        except HTTPException as exc:
            return CouponValidationResponse(
                valid=False,
                code=code.upper().strip(),
                discount_type="unknown",
                discount_value=Decimal("0.00"),
                discount_amount=Decimal("0.00"),
                message=str(exc.detail),
            )

    async def apply_coupon_to_cart(self, user_id: int, code: str) -> CartResponse:
        """Validate coupon and bind it to the current user's active cart."""
        cart_service = CartService(self.session)
        cart = await cart_service.get_or_create_active_cart(user_id)
        if not cart.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot apply coupon to an empty cart.",
            )

        subtotal = sum(
            (item.unit_price * item.quantity).quantize(Decimal("0.01"))
            for item in cart.items
        )
        coupon = await self.get_and_validate_coupon(code, subtotal)

        await self.cart_repo.update_coupon(cart, coupon.code)
        updated_cart = await self.cart_repo.get_active_cart_for_user(user_id)
        return cart_service.format_cart_response(updated_cart)
