"""Customer orders inspection routes."""

from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.api.dependencies import get_current_user
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.order import OrderResponse
from demo_shop.services.cancellation_service import CancellationService
from demo_shop.services.checkout_service import CheckoutService

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.get(
    "",
    response_model=APIResponse[List[OrderResponse]],
    status_code=status.HTTP_200_OK,
    summary="List Customer Orders",
)
async def list_orders(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[List[OrderResponse]]:
    """List historical finalized orders for the authenticated customer."""
    service = CheckoutService(db)
    orders = await service.list_user_orders(current_user.id)
    return APIResponse(
        status="success",
        message="Orders retrieved.",
        data=orders,
    )


@router.get(
    "/{order_id}",
    response_model=APIResponse[OrderResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Order Details",
)
async def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[OrderResponse]:
    """Retrieve detailed order invoice."""
    service = CheckoutService(db)
    order = await service.get_user_order(current_user.id, order_id, is_admin=current_user.is_admin)
    return APIResponse(
        status="success",
        message="Order details retrieved.",
        data=order,
    )


@router.post(
    "/{order_id}/cancel",
    response_model=APIResponse[OrderResponse],
    status_code=status.HTTP_200_OK,
    summary="Cancel An Order",
)
async def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[OrderResponse]:
    """Cancel a completed order and return its stock."""
    await CancellationService(db).cancel(order_id, current_user.id, is_admin=current_user.is_admin)
    order = await CheckoutService(db).get_user_order(current_user.id, order_id, is_admin=current_user.is_admin)
    return APIResponse(status="success", message="Order cancelled.", data=order)
