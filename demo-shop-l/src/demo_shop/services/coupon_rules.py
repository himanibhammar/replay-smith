"""Pure coupon eligibility rules, shared by the cart (re-checks after edits) and the coupon service."""

from decimal import Decimal
from demo_shop.models.coupon import Coupon


def minimum_purchase(coupon: Coupon) -> Decimal:
    """Smallest cart subtotal the coupon applies to."""
    return Decimal(coupon.min_purchase_amount)


def still_qualifies(coupon: Coupon, subtotal: Decimal) -> bool:
    """True when ``subtotal`` still meets the coupon's minimum purchase amount."""
    return Decimal(subtotal) >= minimum_purchase(coupon)
