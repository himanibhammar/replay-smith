"""Discount coupon entity model."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column
from demo_shop.database import Base


class Coupon(Base):
    """Promotional coupon providing fixed or percentage-based cart discounts."""

    __tablename__ = "coupons"
    __table_args__ = (
        CheckConstraint("discount_value > 0", name="chk_coupon_discount_value_positive"),
        CheckConstraint("min_purchase_amount >= 0", name="chk_coupon_min_purchase_non_negative"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    discount_type: Mapped[str] = mapped_column(String(20), nullable=False)  # "percentage" or "fixed_amount"
    discount_value: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    min_purchase_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
    max_discount_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2), nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def is_currently_valid(self, at_time: Optional[datetime] = None) -> bool:
        """Check whether the coupon is active and within valid timestamp boundaries."""
        if not self.is_active:
            return False
        check_time = at_time or datetime.now(timezone.utc)
        # Handle naive vs aware
        if check_time.tzinfo is None:
            check_time = check_time.replace(tzinfo=timezone.utc)
        valid_from = self.valid_from if self.valid_from.tzinfo else self.valid_from.replace(tzinfo=timezone.utc)
        valid_until = self.valid_until if self.valid_until.tzinfo else self.valid_until.replace(tzinfo=timezone.utc)
        return valid_from <= check_time <= valid_until

    def __repr__(self) -> str:
        return f"<Coupon code='{self.code}' type='{self.discount_type}' val={self.discount_value}>"
