"""Product catalog data access repository."""

from decimal import Decimal
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.product import Product


class ProductRepository:
    """Encapsulates database operations for Product entities."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, product_id: int) -> Optional[Product]:
        """Fetch product by primary key."""
        stmt = select(Product).where(Product.id == product_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_active(self) -> List[Product]:
        """List all active products."""
        stmt = select(Product).where(Product.is_active.is_(True)).order_by(Product.id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self, name: str, description: str, price: Decimal, stock_quantity: int
    ) -> Product:
        """Create and persist a new product."""
        product = Product(
            name=name.strip(),
            description=description.strip(),
            price=price,
            stock_quantity=stock_quantity,
            is_active=True,
        )
        self.session.add(product)
        await self.session.flush()
        await self.session.refresh(product)
        return product

    async def update(
        self,
        product: Product,
        name: Optional[str] = None,
        description: Optional[str] = None,
        price: Optional[Decimal] = None,
        stock_quantity: Optional[int] = None,
        is_active: Optional[bool] = None,
    ) -> Product:
        """Update existing product fields."""
        if name is not None:
            product.name = name.strip()
        if description is not None:
            product.description = description.strip()
        if price is not None:
            product.price = price
        if stock_quantity is not None:
            product.stock_quantity = stock_quantity
        if is_active is not None:
            product.is_active = is_active
        await self.session.flush()
        await self.session.refresh(product)
        return product
