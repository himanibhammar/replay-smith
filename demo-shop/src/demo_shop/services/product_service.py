"""Product catalog business logic."""

from typing import List
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.repositories.product_repo import ProductRepository
from demo_shop.schemas.product import ProductCreateRequest, ProductResponse, ProductUpdateRequest


class ProductService:
    """Orchestrates product listing, retrieval, and administrative updates."""

    def __init__(self, session: AsyncSession) -> None:
        self.product_repo = ProductRepository(session)

    async def list_products(self) -> List[ProductResponse]:
        """List all active products in catalog."""
        products = await self.product_repo.list_active()
        return [ProductResponse.model_validate(p) for p in products]

    async def get_product(self, product_id: int) -> ProductResponse:
        """Retrieve single product by ID."""
        product = await self.product_repo.get_by_id(product_id)
        if not product or not product.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found.",
            )
        return ProductResponse.model_validate(product)

    async def create_product(self, req: ProductCreateRequest) -> ProductResponse:
        """Create new product entry (Admin only)."""
        product = await self.product_repo.create(
            name=req.name,
            description=req.description,
            price=req.price,
            stock_quantity=req.stock_quantity,
        )
        return ProductResponse.model_validate(product)

    async def update_product(self, product_id: int, req: ProductUpdateRequest) -> ProductResponse:
        """Update existing product details (Admin only)."""
        product = await self.product_repo.get_by_id(product_id)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found.",
            )
        updated = await self.product_repo.update(
            product=product,
            name=req.name,
            description=req.description,
            price=req.price,
            stock_quantity=req.stock_quantity,
            is_active=req.is_active,
        )
        return ProductResponse.model_validate(updated)
