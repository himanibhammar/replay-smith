"""Login sessions. Access tokens carry a session id (sid); refreshing a token rotates the session and moves the user's carts with it."""

import secrets
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.storefront import UserSession
from demo_shop.repositories.cart_repo import CartRepository
from demo_shop.repositories.storefront_repo import SessionRepository
from demo_shop.services.audit_service import AuditService


class SessionService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = SessionRepository(session)
        self.cart_repo = CartRepository(session)
        self.audit = AuditService(session)

    async def start(self, user_id: int) -> str:
        """Open a new session and return its id."""
        sid = secrets.token_hex(12)
        await self.repo.create(sid, user_id)
        return sid

    async def require_active(self, sid: str, user_id: int) -> UserSession:
        row = await self.repo.get_by_sid(sid)
        if row is None or not row.is_active or row.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is no longer valid.")
        return row

    async def rotate(self, user_id: int, old_sid: str) -> str:
        """Replace ``old_sid`` with a fresh session and carry every active cart of the user over to it."""
        old = await self.require_active(old_sid, user_id)
        new_sid = await self.start(user_id)
        moved = await self.cart_repo.reassign_session(user_id, old_sid, new_sid)
        await self.repo.deactivate(old)
        await self.audit.record(user_id, "session.rotate", "session", old.id, f"carts_moved={moved}")
        return new_sid
