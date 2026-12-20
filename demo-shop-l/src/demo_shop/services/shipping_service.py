"""Delivery methods and shipping charges."""

from decimal import Decimal
from typing import Dict, Optional
from fastapi import HTTPException, status
from demo_shop.config import DemoShopSettings, get_settings

METHODS: Dict[str, Dict[str, Decimal]] = {
    "pickup": {"base": Decimal("0.00"), "per_extra_five": Decimal("0.00")},
    "standard": {"base": Decimal("99.00"), "per_extra_five": Decimal("40.00")},
    "express": {"base": Decimal("249.00"), "per_extra_five": Decimal("90.00")},
}


class ShippingService:
    """Quotes delivery charges. Orders above the free-shipping threshold ship standard delivery for free."""

    def __init__(self, settings: Optional[DemoShopSettings] = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def validate_method(method: Optional[str]) -> Optional[str]:
        if method is None:
            return None
        key = method.strip().lower()
        if key not in METHODS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown delivery method '{method}'.")
        return key

    def quote(self, method: Optional[str], goods_total: Decimal, total_quantity: int) -> Decimal:
        """Delivery charge for a cart. No selected method means no charge is added yet."""
        key = self.validate_method(method)
        if key is None:
            return Decimal("0.00")
        rule = METHODS[key]
        if key == "standard" and Decimal(goods_total) >= self.settings.free_shipping_threshold:
            return Decimal("0.00")
        extra_blocks = max(0, (int(total_quantity) - 1) // 5)
        return (rule["base"] + rule["per_extra_five"] * extra_blocks).quantize(Decimal("0.01"))

    def options(self, goods_total: Decimal, total_quantity: int) -> Dict[str, str]:
        """Charge for every delivery method, as strings for the API."""
        return {name: str(self.quote(name, goods_total, total_quantity)) for name in METHODS}
