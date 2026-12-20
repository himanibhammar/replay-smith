"""Coupon data access repository."""

from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.coupon import Coupon


class CouponRepository:
    """Encapsulates database operations for promotional coupons."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_code(self, code: str) -> Optional[Coupon]:
        """Fetch coupon by unique code."""
        stmt = select(Coupon).where(Coupon.code == code.upper().strip())
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_active(self) -> List[Coupon]:
        """List all active coupons."""
        stmt = select(Coupon).where(Coupon.is_active.is_(True)).order_by(Coupon.id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        code: str,
        discount_type: str,
        discount_value: Decimal,
        min_purchase_amount: Decimal,
        valid_from: datetime,
        valid_until: datetime,
        max_discount_amount: Optional[Decimal] = None,
        is_active: bool = True,
    ) -> Coupon:
        """Create and persist a new coupon."""
        coupon = Coupon(
            code=code.upper().strip(),
            discount_type=discount_type.lower().strip(),
            discount_value=discount_value,
            min_purchase_amount=min_purchase_amount,
            max_discount_amount=max_discount_amount,
            valid_from=valid_from,
            valid_until=valid_until,
            is_active=is_active,
        )
        self.session.add(coupon)
        await self.session.flush()
        await self.session.refresh(coupon)
        return coupon
