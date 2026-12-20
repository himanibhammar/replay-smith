"""Authentication and password management services."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import jwt
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.config import get_settings
from demo_shop.models.user import User
from demo_shop.repositories.storefront_repo import SessionRepository
from demo_shop.repositories.user_repo import UserRepository
from demo_shop.schemas.auth import TokenResponse, UserRegisterRequest, UserResponse


def hash_password(password: str) -> str:
    """Hash password using PBKDF2 HMAC SHA-256 with a unique cryptographic salt."""
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    )
    return f"{salt}${key.hex()}"


def verify_password(password: str, hashed_password: str) -> bool:
    """Verify raw password against salt$hash format."""
    try:
        salt, expected_hash = hashed_password.split("$", 1)
        calculated_key = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            100_000,
        )
        return secrets.compare_digest(calculated_key.hex(), expected_hash)
    except Exception:
        return False


def create_access_token(user_id: int, email: str, is_admin: bool, sid: Optional[str] = None) -> str:
    """Generate signed JWT access token for user session."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.jwt_expiration_minutes)
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "is_admin": is_admin,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    if sid:
        payload["sid"] = sid
    return jwt.encode(
        payload,
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate JWT access token."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )


class AuthService:
    """Orchestrates user registration, authentication, and token management."""

    def __init__(self, session: AsyncSession) -> None:
        self.user_repo = UserRepository(session)
        self.sessions = SessionRepository(session)

    async def register(self, req: UserRegisterRequest) -> UserResponse:
        """Register a new customer account."""
        existing = await self.user_repo.get_by_email(req.email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Email '{req.email}' is already registered.",
            )
        hashed = hash_password(req.password)
        user = await self.user_repo.create(name=req.name, email=req.email, password_hash=hashed)
        return UserResponse.model_validate(user)

    async def login(self, email: str, password: str) -> TokenResponse:
        """Authenticate user credentials and issue an access token."""
        user = await self.user_repo.get_by_email(email)
        if not user or not verify_password(password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is deactivated.",
            )
        sid = secrets.token_hex(12)
        await self.sessions.create(sid, user.id)
        token = create_access_token(user.id, user.email, user.is_admin, sid=sid)
        return TokenResponse(
            access_token=token,
            token_type="bearer",
            user=UserResponse.model_validate(user),
        )
