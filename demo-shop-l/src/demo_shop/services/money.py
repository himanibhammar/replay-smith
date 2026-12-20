"""Currency helpers shared by pricing, tax and refunds. All amounts are two-decimal rupee values."""

from decimal import ROUND_HALF_UP, Decimal
from typing import List, Sequence

CENT = Decimal("0.01")


def to_money(value: Decimal) -> Decimal:
    """Round a value to whole paise using half-up rounding."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def spread_remainder(floored: Sequence[Decimal], raw: Sequence[Decimal], total: Decimal) -> List[Decimal]:
    """Make rounded shares add up to ``total`` exactly.

    ``floored`` are the exact shares rounded DOWN to paise and ``raw`` the unrounded shares. The paise lost to rounding are handed back
    one at a time to the shares that lost the most (ties go to the earlier line), so the result always sums to ``total``.
    """
    leftover = int(((Decimal(total) - sum(floored, Decimal("0.00"))) / CENT).to_integral_value(ROUND_HALF_UP))
    order = sorted(range(len(raw)), key=lambda i: (raw[i] - floored[i], -i), reverse=True)
    shares = list(floored)
    for index in order[: max(leftover, 0)]:
        shares[index] += CENT
    return shares
