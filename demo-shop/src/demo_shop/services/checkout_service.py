"""Transactional checkout and order processing service."""

import logging
from decimal import Decimal
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.models.cart import Cart
from demo_shop.models.order import Order
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.coupon_repo import CouponRepository
from demo_shop.repositories.order_repo import OrderRepository
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.schemas.order import OrderItemResponse, OrderResponse
from demo_shop.services.coupon_service import CouponService

logger = logging.getLogger("demo_shop.checkout")


class CheckoutService:
    """Coordinates atomic inventory locking, invoice calculation, and order generation."""

    def __init__(
        self, session: AsyncSession, settings: Optional["DemoShopSettings"] = None
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.cart_repo = CartRepository(session)
        self.product_repo = ProductRepository(session)
        self.coupon_repo = CouponRepository(session)
        self.order_repo = OrderRepository(session)
        self.coupon_service = CouponService(session)

    def format_order_response(self, order: Order) -> OrderResponse:
        """Convert Order model into structured invoice response."""
        items_dto = [
            OrderItemResponse(
                id=item.id,
                product_id=item.product_id,
                product_name=item.product.name if item.product else f"Product #{item.product_id}",
                quantity=item.quantity,
                unit_price=item.unit_price,
                total_price=item.total_price,
            )
            for item in order.items
        ]
        return OrderResponse(
            id=order.id,
            user_id=order.user_id,
            order_status=order.order_status,
            subtotal=order.subtotal,
            discount_amount=order.discount_amount,
            tax_amount=order.tax_amount,
            total_amount=order.total_amount,
            coupon_code=order.coupon_code,
            items=items_dto,
            created_at=order.created_at,
        )

    async def list_user_orders(self, user_id: int) -> List[OrderResponse]:
        """Retrieve order history for user."""
        orders = await self.order_repo.list_by_user(user_id)
        return [self.format_order_response(o) for o in orders]

    async def get_user_order(self, user_id: int, order_id: int, is_admin: bool = False) -> OrderResponse:
        """Retrieve specific order details ensuring user ownership."""
        order = await self.order_repo.get_by_id(order_id)
        if not order:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Order with ID {order_id} not found.",
            )
        if not is_admin and order.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied to requested order.",
            )
        return self.format_order_response(order)

    async def process_checkout(self, user_id: int) -> OrderResponse:
        """Execute transactional checkout."""
        settings = self.settings

        # 1. Fetch and validate active cart
        cart = await self.cart_repo.get_active_cart_for_user(user_id)
        if not cart or not cart.items:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot checkout: active cart is empty.",
            )

        # 2. Verify stock inventory for all items
        for item in cart.items:
            product = await self.product_repo.get_by_id(item.product_id)
            if not product or not product.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Product '{item.product.name if item.product else item.product_id}' is no longer available.",
                )
            if item.quantity > product.stock_quantity:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Insufficient inventory for '{product.name}'. "
                        f"Requested {item.quantity}, available {product.stock_quantity}."
                    ),
                )

        # 3. Compute Subtotal
        subtotal = sum(
            (item.unit_price * item.quantity).quantize(Decimal("0.01"))
            for item in cart.items
        )

        # 4. Evaluate Coupon Discount
        discount_amount = Decimal("0.00")
        coupon_code: Optional[str] = None
        if cart.applied_coupon_code:
            coupon = await self.coupon_service.get_and_validate_coupon(
                cart.applied_coupon_code, subtotal
            )
            coupon_code = coupon.code

            # ------------------------------------------------------------------
            # Controlled Benchmark Defect: BUG-001 (Coupon Calculation Defect)
            # ------------------------------------------------------------------
            if settings.bug_mode and coupon.discount_type == "fixed_amount":
                # BUGGY VARIANT:
                # The developer erroneously treated the fixed discount numeric value as a percentage
                # rate (e.g., 200% instead of a flat ₹200.00 reduction).
                # This causes the discount to blow up, violating invoice ledger constraints and
                # triggering an internal 500 error when finalizing the order.
                discount_amount = (subtotal * coupon.discount_value) / Decimal("100.00")
                if discount_amount > subtotal:
                    logger.error(
                        "BUG-001 TRIGGERED: Computed discount %s exceeds subtotal %s",
                        discount_amount,
                        subtotal,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail={
                            "error_code": "INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL",
                            "message": (
                                f"Internal invoice calculation failure: computed discount {discount_amount} "
                                f"exceeds cart subtotal {subtotal}. Financial ledger integrity violated."
                            ),
                            "discount_amount": str(discount_amount),
                            "subtotal": str(subtotal),
                            "violated_invariant": "discount_amount <= subtotal",
                        },
                    )
            else:
                # FIXED / CLEAN VARIANT:
                # Mathematically correct discount calculation bounded by subtotal.
                discount_amount = self.coupon_service.calculate_discount(coupon, subtotal)

        # 5. Compute Tax & Final Total
        taxable_base = max(Decimal("0.00"), subtotal - discount_amount)
        tax_amount = (taxable_base * settings.tax_rate).quantize(Decimal("0.01"))
        total_amount = (taxable_base + tax_amount).quantize(Decimal("0.01"))

        # 6. Create Order and OrderItems
        order = await self.order_repo.create_order(
            user_id=user_id,
            cart_id=cart.id,
            subtotal=subtotal,
            discount_amount=discount_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            coupon_code=coupon_code,
            order_status="completed",
        )

        for item in cart.items:
            line_total = (item.unit_price * item.quantity).quantize(Decimal("0.01"))
            await self.order_repo.add_order_item(
                order_id=order.id,
                product_id=item.product_id,
                quantity=item.quantity,
                unit_price=item.unit_price,
                total_price=line_total,
            )
            # Deduct inventory stock
            product = await self.product_repo.get_by_id(item.product_id)
            if product:
                product.stock_quantity -= item.quantity
                await self.session.flush()

        # 7. Mark cart as checked out
        cart.status = "checked_out"
        await self.session.flush()

        # Invalidate session cache for order items to reload line items
        order_id = order.id
        self.session.expire(order, ["items"])

        # Fetch finalized order with all relationships loaded
        final_order = await self.order_repo.get_by_id(order_id)
        if not final_order:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to finalize order.",
            )

        return self.format_order_response(final_order)
