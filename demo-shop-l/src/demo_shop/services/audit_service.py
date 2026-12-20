"""Append-only audit trail for state-changing store actions."""

from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from demo_shop.models.storefront import AuditEntry
from demo_shop.repositories.storefront_repo import AuditRepository


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self.repo = AuditRepository(session)

    async def record(self, actor_id: Optional[int], action: str, entity: str, entity_id: Optional[int] = None, detail: str = "") -> AuditEntry:
        """Write one audit row. Detail text is trimmed so a single row cannot grow without bound."""
        return await self.repo.add(actor_id, action, entity, entity_id, detail[:500])

    async def recent(self, limit: int = 50) -> List[AuditEntry]:
        return await self.repo.list_recent(max(1, min(int(limit), 200)))
