"""Order and order items data access repository."""

from decimal import Decimal
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from demo_shop.models.order import Order, OrderItem


class OrderRepository:
    """Encapsulates database operations for customer Orders and OrderItems."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, order_id: int) -> Optional[Order]:
        """Fetch order with items and product references by primary key."""
        stmt = (
            select(Order)
            .where(Order.id == order_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_user(self, user_id: int) -> List[Order]:
        """List orders belonging to a specific user."""
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
            .order_by(Order.id.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create_order(
        self,
        user_id: int,
        cart_id: Optional[int],
        subtotal: Decimal,
        discount_amount: Decimal,
        tax_amount: Decimal,
        total_amount: Decimal,
        coupon_code: Optional[str] = None,
        order_status: str = "completed",
    ) -> Order:
        """Create and persist a new customer order header."""
        order = Order(
            user_id=user_id,
            cart_id=cart_id,
            subtotal=subtotal,
            discount_amount=discount_amount,
            tax_amount=tax_amount,
            total_amount=total_amount,
            coupon_code=coupon_code,
            order_status=order_status,
        )
        self.session.add(order)
        await self.session.flush()
        await self.session.refresh(order)
        return order

    async def add_order_item(
        self,
        order_id: int,
        product_id: int,
        quantity: int,
        unit_price: Decimal,
        total_price: Decimal,
    ) -> OrderItem:
        """Create and persist an individual order line item snapshot."""
        item = OrderItem(
            order_id=order_id,
            product_id=product_id,
            quantity=quantity,
            unit_price=unit_price,
            total_price=total_price,
        )
        self.session.add(item)
        await self.session.flush()
        return item
