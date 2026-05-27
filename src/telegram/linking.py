"""Liaison d'un chat Telegram à un compte web existant via un code court.

Le dashboard appelle `create_link_code` pour générer `t.me/<bot>?start=<code>`.
`/start <code>` (handlers) consomme le code et relie le `telegram_user_id` au
User déjà créé lors de l'inscription web. Calqué sur les magic links dashboard.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.telegram_link import TelegramLinkCode
from src.models.tenant import Tenant, User
from src.security.tokens import generate_token, hash_token

LINK_CODE_TTL = timedelta(days=7)


def _aware(dt: datetime) -> datetime:
    """SQLite renvoie des datetimes naïfs ; on les rend comparables en UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def create_link_code(db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Génère un code de liaison Telegram à usage unique (7 j). Retourne le code en clair."""
    plaintext = generate_token()
    db.add(
        TelegramLinkCode(
            tenant_id=tenant_id,
            user_id=user_id,
            code_hash=hash_token(plaintext),
            expires_at=datetime.now(UTC) + LINK_CODE_TTL,
        )
    )
    await db.commit()
    return plaintext


async def consume_link_code(db: AsyncSession, plaintext: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Consomme un code de liaison. Retourne (tenant_id, user_id) si valide, sinon None.

    Invalidations : code inconnu, expiré, ou déjà consommé.
    """
    row = (
        await db.execute(select(TelegramLinkCode).where(TelegramLinkCode.code_hash == hash_token(plaintext)))
    ).scalar_one_or_none()
    if row is None:
        return None
    now = datetime.now(UTC)
    if row.consumed_at is not None or _aware(row.expires_at) < now:
        return None
    row.consumed_at = now
    await db.commit()
    return row.tenant_id, row.user_id


async def link_telegram_from_code(db: AsyncSession, plaintext: str, telegram_user_id: int) -> Tenant | None:
    """Consomme un code et relie ce chat Telegram au User existant du compte web.

    Retourne le Tenant relié si le code est valide, sinon None (code inconnu,
    expiré ou déjà consommé).
    """
    ids = await consume_link_code(db, plaintext)
    if ids is None:
        return None
    tenant_id, user_id = ids

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        return None
    user.telegram_user_id = telegram_user_id
    await db.commit()

    return (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
