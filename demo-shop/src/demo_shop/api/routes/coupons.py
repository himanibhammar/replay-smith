"""Coupon promotion routes."""

from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.database import get_db
from demo_shop.schemas.common import APIResponse
from demo_shop.schemas.coupon import CouponResponse, CouponValidateRequest, CouponValidationResponse
from demo_shop.services.coupon_service import CouponService

router = APIRouter(prefix="/coupons", tags=["Coupons"])


@router.get(
    "",
    response_model=APIResponse[List[CouponResponse]],
    status_code=status.HTTP_200_OK,
    summary="List Active Coupons",
)
async def list_coupons(db: AsyncSession = Depends(get_db)) -> APIResponse[List[CouponResponse]]:
    """Retrieve all currently active promotional coupons."""
    service = CouponService(db)
    coupons = await service.list_active_coupons()
    return APIResponse(
        status="success",
        message="Coupons retrieved.",
        data=coupons,
    )


@router.post(
    "/validate",
    response_model=APIResponse[CouponValidationResponse],
    status_code=status.HTTP_200_OK,
    summary="Validate Coupon Code",
)
async def validate_coupon(
    req: CouponValidateRequest,
    db: AsyncSession = Depends(get_db),
) -> APIResponse[CouponValidationResponse]:
    """Test validity and compute prospective discount for a subtotal amount."""
    service = CouponService(db)
    result = await service.validate_coupon(req.code, req.subtotal)
    return APIResponse(
        status="success" if result.valid else "error",
        message=result.message,
        data=result,
    )
