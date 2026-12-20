"""Cart pricing: discounts spread across lines, tax per line, delivery, and the ledger invariants every priced cart must satisfy."""

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal
from typing import List, Optional, Sequence
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.config import DemoShopSettings, get_settings
from demo_shop.models.cart import Cart
from demo_shop.services.coupon_service import CouponService
from demo_shop.services.loyalty_service import LoyaltyService
from demo_shop.services.money import CENT, spread_remainder, to_money
from demo_shop.services.shipping_service import ShippingService
from demo_shop.services.tax_service import TaxService


@dataclass
class PricedLine:
    product_id: int
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    discount_share: Decimal = Decimal("0.00")
    taxable: Decimal = Decimal("0.00")
    tax: Decimal = Decimal("0.00")


@dataclass
class PriceBreakdown:
    lines: List[PricedLine] = field(default_factory=list)
    subtotal: Decimal = Decimal("0.00")
    coupon_code: Optional[str] = None
    coupon_discount: Decimal = Decimal("0.00")
    loyalty_discount: Decimal = Decimal("0.00")
    total_discount: Decimal = Decimal("0.00")
    taxable_total: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    shipping_amount: Decimal = Decimal("0.00")
    total_amount: Decimal = Decimal("0.00")


def allocate_discount(line_totals: Sequence[Decimal], discount: Decimal) -> List[Decimal]:
    """Split ``discount`` over the lines in proportion to their value; the shares add up to the discount exactly."""
    weight = sum(line_totals, Decimal("0.00"))
    if weight <= 0 or Decimal(discount) <= 0:
        return [Decimal("0.00") for _ in line_totals]
    raw = [Decimal(discount) * total / weight for total in line_totals]
    floored = [share.quantize(CENT, rounding=ROUND_DOWN) for share in raw]
    return spread_remainder(floored, raw, Decimal(discount))


class PricingService:
    def __init__(self, session: AsyncSession, settings: Optional[DemoShopSettings] = None) -> None:
        self.settings = settings or get_settings()
        self.coupons = CouponService(session)
        self.loyalty = LoyaltyService(session, self.settings)
        self.shipping = ShippingService(self.settings)
        self.tax = TaxService(self.settings.tax_rate)

    async def price_cart(self, cart: Cart, user_id: int) -> PriceBreakdown:
        """Price the cart as it would be invoiced right now. Raises 400 for an invalid coupon or redemption."""
        lines = [
            PricedLine(i.product_id, i.quantity, i.unit_price, to_money(i.unit_price * i.quantity)) for i in cart.items
        ]
        out = PriceBreakdown(lines=lines, subtotal=sum((l.line_total for l in lines), Decimal("0.00")))
        if cart.applied_coupon_code:
            coupon = await self.coupons.get_and_validate_coupon(cart.applied_coupon_code, out.subtotal)
            out.coupon_code = coupon.code
            out.coupon_discount = self.coupons.calculate_discount(coupon, out.subtotal)
        out.loyalty_discount = await self.loyalty.check_redeemable(
            user_id, cart.loyalty_points_redeemed, out.subtotal - out.coupon_discount
        )
        out.total_discount = out.coupon_discount + out.loyalty_discount
        shares = allocate_discount([l.line_total for l in lines], out.total_discount)
        for line, share in zip(lines, shares):
            line.discount_share = share
            line.taxable = line.line_total - share
        taxes = self.tax.line_taxes([l.taxable for l in lines])
        for line, tax in zip(lines, taxes):
            line.tax = tax
        out.taxable_total = sum((l.taxable for l in lines), Decimal("0.00"))
        out.tax_amount = sum((l.tax for l in lines), Decimal("0.00"))
        quantity = sum(l.quantity for l in lines)
        out.shipping_amount = self.shipping.quote(cart.shipping_method, out.subtotal - out.total_discount, quantity)
        out.total_amount = out.taxable_total + out.tax_amount + out.shipping_amount
        self.assert_balanced(out)
        return out

    def assert_balanced(self, p: PriceBreakdown) -> None:
        """Ledger invariants. A priced cart that violates one cannot be invoiced."""
        problems = []
        if sum((l.discount_share for l in p.lines), Decimal("0.00")) != p.total_discount:
            problems.append("discount_shares_sum")
        if p.taxable_total != p.subtotal - p.total_discount:
            problems.append("taxable_total")
        if p.tax_amount != self.tax.order_tax(p.taxable_total):
            problems.append("tax_total")
        if problems:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"error_code": "LEDGER_IMBALANCE", "violated": problems},
            )
