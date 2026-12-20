"""FastAPI dependencies for authentication and authorization."""

from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.database import get_db
from demo_shop.models.user import User
from demo_shop.repositories.user_repo import UserRepository
from demo_shop.services.auth_service import decode_access_token

security = HTTPBearer(auto_error=True)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    session: AsyncSession = Depends(get_db),
) -> User:
    """Validate JWT token and return authenticated User record."""
    payload = decode_access_token(credentials.credentials)
    user_id_str: Optional[str] = payload.get("sub")
    if not user_id_str or not user_id_str.isdigit():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload subject.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_repo = UserRepository(session)
    user = await user_repo.get_by_id(int(user_id_str))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer active or exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_session_id(credentials: HTTPAuthorizationCredentials = Depends(security)) -> Optional[str]:
    """Session id carried by the access token (None for tokens issued without one)."""
    sid = decode_access_token(credentials.credentials).get("sid")
    return str(sid) if sid else None


async def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Enforce administrator privileges."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return current_user
