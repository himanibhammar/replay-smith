"""Data access for sessions, stock reservations, loyalty points, audit entries and return requests."""

from decimal import Decimal
from typing import List, Optional
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.order import Order
from demo_shop.models.storefront import AuditEntry, InventoryReservation, LoyaltyEntry, ReturnRequest, UserSession


class SessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, sid: str, user_id: int) -> UserSession:
        row = UserSession(sid=sid, user_id=user_id, is_active=True)
        self.session.add(row)
        await self.session.flush()
        return row

    async def get_by_sid(self, sid: str) -> Optional[UserSession]:
        result = await self.session.execute(select(UserSession).where(UserSession.sid == sid))
        return result.scalar_one_or_none()

    async def deactivate(self, row: UserSession) -> None:
        row.is_active = False
        await self.session.flush()


class ReservationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, ref: str, product_id: int, quantity: int) -> InventoryReservation:
        row = InventoryReservation(ref=ref, product_id=product_id, quantity=quantity, status="held")
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_by_ref(self, ref: str, status: Optional[str] = None) -> List[InventoryReservation]:
        stmt = select(InventoryReservation).where(InventoryReservation.ref == ref)
        if status is not None:
            stmt = stmt.where(InventoryReservation.status == status)
        result = await self.session.execute(stmt.order_by(InventoryReservation.id))
        return list(result.scalars().all())

    async def held_quantity(self, product_id: int) -> int:
        stmt = select(func.coalesce(func.sum(InventoryReservation.quantity), 0)).where(
            InventoryReservation.product_id == product_id, InventoryReservation.status == "held"
        )
        return int((await self.session.execute(stmt)).scalar_one())


class LoyaltyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, user_id: int, points: int, reason: str, order_id: Optional[int] = None) -> LoyaltyEntry:
        row = LoyaltyEntry(user_id=user_id, points=points, reason=reason, order_id=order_id)
        self.session.add(row)
        await self.session.flush()
        return row

    async def balance(self, user_id: int) -> int:
        stmt = select(func.coalesce(func.sum(LoyaltyEntry.points), 0)).where(LoyaltyEntry.user_id == user_id)
        return int((await self.session.execute(stmt)).scalar_one())


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, actor_id: Optional[int], action: str, entity: str, entity_id: Optional[int], detail: str = "") -> AuditEntry:
        row = AuditEntry(actor_id=actor_id, action=action, entity=entity, entity_id=entity_id, detail=detail)
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_recent(self, limit: int = 50) -> List[AuditEntry]:
        result = await self.session.execute(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(limit))
        return list(result.scalars().all())


class ReturnRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, order_id: int, user_id: int, product_id: int, quantity: int, refund_amount: Decimal) -> ReturnRequest:
        row = ReturnRequest(order_id=order_id, user_id=user_id, product_id=product_id, quantity=quantity, refund_amount=refund_amount)
        self.session.add(row)
        await self.session.flush()
        return row

    async def returned_quantity(self, order_id: int, product_id: int) -> int:
        stmt = select(func.coalesce(func.sum(ReturnRequest.quantity), 0)).where(
            ReturnRequest.order_id == order_id, ReturnRequest.product_id == product_id
        )
        return int((await self.session.execute(stmt)).scalar_one())

    async def list_for_user(self, user_id: int) -> List[ReturnRequest]:
        result = await self.session.execute(select(ReturnRequest).where(ReturnRequest.user_id == user_id).order_by(ReturnRequest.id))
        return list(result.scalars().all())


class SalesRepository:
    """Read-only aggregates used by the reports service."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def order_totals(self) -> dict:
        stmt = select(
            func.count(Order.id), func.coalesce(func.sum(Order.subtotal), 0), func.coalesce(func.sum(Order.discount_amount), 0),
            func.coalesce(func.sum(Order.tax_amount), 0), func.coalesce(func.sum(Order.total_amount), 0),
        ).where(Order.order_status == "completed")
        row = (await self.session.execute(stmt)).one()
        return {"orders": int(row[0]), "subtotal": Decimal(str(row[1])), "discount": Decimal(str(row[2])), "tax": Decimal(str(row[3])), "total": Decimal(str(row[4]))}
