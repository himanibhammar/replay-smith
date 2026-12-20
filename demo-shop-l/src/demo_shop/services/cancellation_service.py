"""Order cancellation: a completed order is cancelled and its stock goes back on the shelf."""

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.order import Order
from demo_shop.repositories.order_repo import OrderRepository
from demo_shop.services.audit_service import AuditService
from demo_shop.services.inventory_service import InventoryService


class CancellationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.orders = OrderRepository(session)
        self.inventory = InventoryService(session)
        self.audit = AuditService(session)

    async def cancel(self, order_id: int, user_id: int, is_admin: bool = False) -> Order:
        order = await self.orders.get_by_id(order_id)
        if order is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
        if order.user_id != user_id and not is_admin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This order belongs to another customer.")
        if order.order_status != "completed":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error_code": "ORDER_NOT_CANCELLABLE", "status": order.order_status})
        await self.inventory.restock(list(order.items))
        order.order_status = "cancelled"
        await self.audit.record(user_id, "order.cancelled", "order", order.id, f"lines={len(order.items)}")
        await self.session.flush()
        return order
