"""Payment authorisation against the customer's credit limit (simulated gateway, deterministic)."""

from decimal import Decimal
from demo_shop.models.user import User


class PaymentDeclined(Exception):
    """The gateway refused the amount."""

    def __init__(self, amount: Decimal, limit: Decimal) -> None:
        super().__init__("payment declined")
        self.amount, self.limit = amount, limit


class PaymentService:
    def authorize(self, user: User, amount: Decimal) -> str:
        """Authorise ``amount`` for the user; returns a payment reference or raises PaymentDeclined."""
        if Decimal(amount) > Decimal(user.credit_limit):
            raise PaymentDeclined(Decimal(amount), Decimal(user.credit_limit))
        return f"auth-{user.id}-{int(Decimal(amount) * 100)}"
