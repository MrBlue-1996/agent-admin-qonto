"""Onboarding message builders — implemented in Task 3."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def build_railway_messages(session: "AsyncSession", tenant_id: UUID) -> list[str]:
    """Return onboarding messages for the 'paid' step (deploy on Railway)."""
    raise NotImplementedError("build_railway_messages will be implemented in Task 3")
