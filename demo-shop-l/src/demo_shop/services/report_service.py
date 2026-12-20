"""Administrator sales reporting."""

from decimal import Decimal
from typing import Dict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.order import OrderItem
from demo_shop.models.product import Product
from demo_shop.repositories.storefront_repo import SalesRepository


class ReportService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.sales = SalesRepository(session)

    async def sales_summary(self) -> Dict[str, str]:
        """Totals over completed orders, as strings so the API never rounds them."""
        data = await self.sales.order_totals()
        average = (data["total"] / data["orders"]).quantize(Decimal("0.01")) if data["orders"] else Decimal("0.00")
        return {"orders": str(data["orders"]), "subtotal": str(data["subtotal"]), "discount": str(data["discount"]),
                "tax": str(data["tax"]), "total": str(data["total"]), "average_order": str(average)}

    async def top_products(self, limit: int = 5) -> list:
        """Best-selling products by units sold."""
        stmt = (
            select(Product.id, Product.name, func.sum(OrderItem.quantity).label("units"))
            .join(OrderItem, OrderItem.product_id == Product.id)
            .group_by(Product.id, Product.name)
            .order_by(func.sum(OrderItem.quantity).desc(), Product.id)
            .limit(max(1, min(limit, 20)))
        )
        rows = (await self.session.execute(stmt)).all()
        return [{"product_id": r[0], "name": r[1], "units": int(r[2])} for r in rows]
