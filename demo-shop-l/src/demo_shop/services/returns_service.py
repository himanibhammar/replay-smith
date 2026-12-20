"""Returns and refunds for completed orders."""

from decimal import Decimal
from typing import List
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.storefront import ReturnRequest
from demo_shop.repositories.order_repo import OrderRepository
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.repositories.storefront_repo import ReturnRepository
from demo_shop.services.audit_service import AuditService
from demo_shop.services.money import to_money


class ReturnsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.orders = OrderRepository(session)
        self.products = ProductRepository(session)
        self.returns = ReturnRepository(session)
        self.audit = AuditService(session)

    async def request_return(self, user_id: int, order_id: int, product_id: int, quantity: int) -> ReturnRequest:
        """Return ``quantity`` units of a product from an order. The refund is the line's paid value, net of its share of the discount."""
        order = await self.orders.get_by_id(order_id)
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
        if order.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to requested order.")
        if order.order_status != "completed":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only completed orders can be returned.")
        item = next((i for i in order.items if i.product_id == product_id), None)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product was not part of the order.")
        already = await self.returns.returned_quantity(order_id, product_id)
        if quantity <= 0 or quantity + already > item.quantity:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Return quantity exceeds what was purchased.")
        paid_ratio = Decimal("1.00") if order.subtotal == 0 else (order.subtotal - order.discount_amount - order.loyalty_amount) / order.subtotal
        refund = to_money(item.unit_price * quantity * paid_ratio)
        row = await self.returns.add(order_id, user_id, product_id, quantity, refund)
        product = await self.products.get_by_id(product_id)
        if product is not None:
            product.stock_quantity += quantity
        await self.session.flush()
        await self.audit.record(user_id, "order.return", "order", order_id, f"product={product_id} qty={quantity} refund={refund}")
        return row

    async def list_returns(self, user_id: int) -> List[ReturnRequest]:
        return await self.returns.list_for_user(user_id)
