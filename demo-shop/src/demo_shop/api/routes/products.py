"""Product catalog routes."""

from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.api.dependencies import get_current_admin
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.product import ProductCreateRequest, ProductResponse, ProductUpdateRequest
from demo_shop.services.product_service import ProductService

router = APIRouter(prefix="/products", tags=["Products"])


@router.get(
    "",
    response_model=APIResponse[List[ProductResponse]],
    status_code=status.HTTP_200_OK,
    summary="List Active Products",
)
async def list_products(db: AsyncSession = Depends(get_db)) -> APIResponse[List[ProductResponse]]:
    """Retrieve catalog of all active products."""
    service = ProductService(db)
    products = await service.list_products()
    return APIResponse(
        status="success",
        message="Products retrieved successfully.",
        data=products,
    )


@router.get(
    "/{product_id}",
    response_model=APIResponse[ProductResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Product Details",
)
async def get_product(product_id: int, db: AsyncSession = Depends(get_db)) -> APIResponse[ProductResponse]:
    """Retrieve detailed information for a single product."""
    service = ProductService(db)
    product = await service.get_product(product_id)
    return APIResponse(
        status="success",
        message="Product details retrieved.",
        data=product,
    )


@router.post(
    "",
    response_model=APIResponse[ProductResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create Product (Admin Only)",
)
async def create_product(
    req: ProductCreateRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[ProductResponse]:
    """Add a new product to the catalog."""
    service = ProductService(db)
    product = await service.create_product(req)
    return APIResponse(
        status="success",
        message="Product created successfully.",
        data=product,
    )


@router.patch(
    "/{product_id}",
    response_model=APIResponse[ProductResponse],
    status_code=status.HTTP_200_OK,
    summary="Update Product (Admin Only)",
)
async def update_product(
    product_id: int,
    req: ProductUpdateRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[ProductResponse]:
    """Update product information or inventory stock."""
    service = ProductService(db)
    product = await service.update_product(product_id, req)
    return APIResponse(
        status="success",
        message="Product updated successfully.",
        data=product,
    )
