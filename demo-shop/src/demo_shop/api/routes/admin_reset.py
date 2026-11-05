"""Administrative reset endpoint for automated testing and sandbox replay."""

from fastapi import APIRouter, Depends, HTTPException, status
from demo_shop.api.dependencies import get_current_user
from demo_shop.config import get_settings
from demo_shop.models.user import User
from demo_shop.schemas.common import APIResponse
from demo_shop.seed import reset_and_seed_database

router = APIRouter(prefix="/admin", tags=["Administration"])


@router.post(
    "/reset",
    response_model=APIResponse[dict],
    status_code=status.HTTP_200_OK,
    summary="Reset and Seed Database",
)
async def admin_reset_database(
    current_user: User = Depends(get_current_user),
) -> APIResponse[dict]:
    """Drop, recreate, and seed tables for testing/replay workflows (Admin only)."""
    settings = get_settings()
    if settings.environment == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Database reset hook is disabled in production environments.",
        )

    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required to trigger database reset.",
        )

    counts = await reset_and_seed_database()
    return APIResponse(
        status="success",
        message="DemoShop database reset and seeded successfully.",
        data=counts,
    )
