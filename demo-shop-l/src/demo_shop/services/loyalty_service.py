"""Loyalty points: earning on completed orders and redeeming them as a discount on the cart."""

from decimal import Decimal
from typing import Optional
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.repositories.storefront_repo import LoyaltyRepository
from demo_shop.services.money import to_money


class LoyaltyService:
    def __init__(self, session: AsyncSession, settings: Optional[DemoShopSettings] = None) -> None:
        self.repo = LoyaltyRepository(session)
        self.settings = settings or get_settings()

    async def balance(self, user_id: int) -> int:
        return await self.repo.balance(user_id)

    def points_for_order(self, total_amount: Decimal) -> int:
        """Points earned for an order total: a fixed number of points per full 100 spent."""
        return int(Decimal(total_amount) // Decimal("100")) * self.settings.loyalty_points_per_hundred

    def value_of(self, points: int) -> Decimal:
        return to_money(Decimal(points) * self.settings.loyalty_point_value)

    async def check_redeemable(self, user_id: int, points: int, goods_after_coupon: Decimal) -> Decimal:
        """Validate a redemption request against the balance and the cart value; returns the discount it is worth."""
        if points < 0:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Points to redeem cannot be negative.")
        if points == 0:
            return Decimal("0.00")
        if points > await self.repo.balance(user_id):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not enough loyalty points.")
        value = self.value_of(points)
        if value > Decimal(goods_after_coupon):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Redemption exceeds the cart value.")
        return value

    async def settle_order(self, user_id: int, order_id: int, redeemed_points: int, total_amount: Decimal) -> int:
        """Record redemption and earning for a placed order; returns the points earned."""
        if redeemed_points:
            await self.repo.add(user_id, -redeemed_points, "redeemed", order_id)
        earned = self.points_for_order(total_amount)
        if earned:
            await self.repo.add(user_id, earned, "earned", order_id)
        return earned

    async def grant(self, user_id: int, points: int, reason: str) -> None:
        await self.repo.add(user_id, points, reason)
