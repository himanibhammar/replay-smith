"""Transactional checkout routes."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from demo_shop.api.dependencies import get_current_user, get_session_id
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.order import OrderResponse
from demo_shop.services.checkout_service import CheckoutService

router = APIRouter(prefix="/checkout", tags=["Checkout"])


@router.post(
    "",
    response_model=APIResponse[OrderResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Execute Checkout",
)
async def checkout(
    request: Request,
    current_user: User = Depends(get_current_user),
    sid: Optional[str] = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> APIResponse[OrderResponse]:
    """Execute transactional checkout on the user's active cart."""
    settings = getattr(request.app.state, "settings", None)
    service = CheckoutService(db, settings=settings)
    order = await service.process_checkout(current_user.id, session_id=sid)
    return APIResponse(
        status="success",
        message="Checkout completed and order created successfully.",
        data=order,
    )

