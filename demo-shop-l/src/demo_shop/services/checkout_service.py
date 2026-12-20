"""Transactional checkout and order processing service."""

import logging
from decimal import Decimal
from typing import List, Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.models.order import Order
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.order_repo import OrderRepository
from demo_shop.repositories.user_repo import UserRepository
from demo_shop.schemas.order import OrderItemResponse, OrderResponse
from demo_shop.services.audit_service import AuditService
from demo_shop.services.inventory_service import InventoryService
from demo_shop.services.loyalty_service import LoyaltyService
from demo_shop.services.payment_service import PaymentDeclined, PaymentService
from demo_shop.services.pricing_service import PricingService

logger = logging.getLogger("demo_shop.checkout")


class CheckoutService:
    """Coordinates pricing, stock reservation, payment authorisation and order creation."""

    def __init__(self, session: AsyncSession, settings: Optional["DemoShopSettings"] = None) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.cart_repo = CartRepository(session)
        self.order_repo = OrderRepository(session)
        self.user_repo = UserRepository(session)
        self.pricing = PricingService(session, self.settings)
        self.inventory = InventoryService(session)
        self.payments = PaymentService()
        self.loyalty = LoyaltyService(session, self.settings)
        self.audit = AuditService(session)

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
            shipping_amount=order.shipping_amount,
            loyalty_amount=order.loyalty_amount,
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
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Order with ID {order_id} not found.")
        if not is_admin and order.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to requested order.")
        return self.format_order_response(order)

    async def process_checkout(self, user_id: int, session_id: Optional[str] = None) -> OrderResponse:
        """Execute transactional checkout for the user's active cart."""
        cart = await self.cart_repo.get_active_cart_for_user(user_id)
        if not cart or not cart.items:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot checkout: active cart is empty.")
        if session_id and cart.session_id and cart.session_id != session_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"error_code": "CART_SESSION_MISMATCH", "message": "The cart belongs to a different session."},
            )
        user = await self.user_repo.get_by_id(user_id)
        if user is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists.")

        price = await self.pricing.price_cart(cart, user_id)

        ref = self.inventory.checkout_ref(cart)
        await self.inventory.reserve_for_cart(ref, cart)
        try:
            payment_ref = self.payments.authorize(user, price.total_amount)
        except PaymentDeclined as declined:
            await self.inventory.release(ref)
            await self.audit.record(user_id, "checkout.declined", "cart", cart.id, f"amount={declined.amount}")
            await self.session.commit()  # keep the stock release and the audit row even though the request fails
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={"error_code": "PAYMENT_DECLINED", "amount": str(declined.amount), "limit": str(declined.limit)},
            )

        order = await self.order_repo.create_order(
            user_id=user_id,
            cart_id=cart.id,
            subtotal=price.subtotal,
            discount_amount=price.coupon_discount,
            tax_amount=price.tax_amount,
            total_amount=price.total_amount,
            coupon_code=price.coupon_code,
            order_status="completed",
        )
        order.shipping_amount = price.shipping_amount
        order.loyalty_amount = price.loyalty_discount
        order.payment_ref = payment_ref
        for line in price.lines:
            await self.order_repo.add_order_item(
                order_id=order.id,
                product_id=line.product_id,
                quantity=line.quantity,
                unit_price=line.unit_price,
                total_price=line.line_total,
            )
        await self.inventory.commit(ref)
        await self.loyalty.settle_order(user_id, order.id, cart.loyalty_points_redeemed, price.total_amount)
        cart.status = "checked_out"
        await self.audit.record(user_id, "checkout.completed", "order", order.id, f"total={price.total_amount}")
        await self.session.flush()

        order_id = order.id
        self.session.expire(order, ["items"])
        final_order = await self.order_repo.get_by_id(order_id)
        if not final_order:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to finalize order.")
        return self.format_order_response(final_order)
