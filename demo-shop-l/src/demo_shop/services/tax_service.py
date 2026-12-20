"""Sales tax calculation, per order line, reconciled to the order-level tax."""

from decimal import Decimal
from typing import List, Sequence
from demo_shop.services.money import to_money


class TaxService:
    """Computes tax for the taxable amount of each line and keeps the lines consistent with the order total."""

    def __init__(self, rate: Decimal) -> None:
        self.rate = Decimal(rate)

    def order_tax(self, taxable_total: Decimal) -> Decimal:
        """Tax for the whole order, rounded once."""
        return to_money(Decimal(taxable_total) * self.rate)

    def line_taxes(self, taxable_lines: Sequence[Decimal]) -> List[Decimal]:
        """Per-line tax that adds up to ``order_tax`` of the combined taxable amount."""
        rounded = [to_money(Decimal(line) * self.rate) for line in taxable_lines]
        return self.reconcile(rounded, self.order_tax(sum(taxable_lines, Decimal("0.00"))))

    @staticmethod
    def reconcile(line_taxes: Sequence[Decimal], order_tax: Decimal) -> List[Decimal]:
        """Absorb rounding drift between the sum of rounded line taxes and the order tax into the last taxed line."""
        taxes = list(line_taxes)
        drift = Decimal(order_tax) - sum(taxes, Decimal("0.00"))
        if drift != 0 and taxes:
            taxes[-1] = taxes[-1] + drift
        return taxes
