"""Authentication routes."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.api.dependencies import get_current_user
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.schemas.auth import TokenResponse, UserLoginRequest, UserRegisterRequest, UserResponse
from demo_shop.schemas.common import APIResponse
from demo_shop.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=APIResponse[UserResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Register Customer",
)
async def register(req: UserRegisterRequest, db: AsyncSession = Depends(get_db)) -> APIResponse[UserResponse]:
    """Create a new user account."""
    service = AuthService(db)
    user = await service.register(req)
    return APIResponse(
        status="success",
        message="User registered successfully.",
        data=user,
    )


@router.post(
    "/login",
    response_model=APIResponse[TokenResponse],
    status_code=status.HTTP_200_OK,
    summary="User Login",
)
async def login(req: UserLoginRequest, db: AsyncSession = Depends(get_db)) -> APIResponse[TokenResponse]:
    """Authenticate credentials and receive signed JWT access token."""
    service = AuthService(db)
    token_resp = await service.login(req.email, req.password)
    return APIResponse(
        status="success",
        message="Authentication successful.",
        data=token_resp,
    )


@router.get(
    "/me",
    response_model=APIResponse[UserResponse],
    status_code=status.HTTP_200_OK,
    summary="Current User Profile",
)
async def get_me(current_user: User = Depends(get_current_user)) -> APIResponse[UserResponse]:
    """Retrieve authenticated user's profile."""
    return APIResponse(
        status="success",
        message="Profile retrieved.",
        data=UserResponse.model_validate(current_user),
    )
