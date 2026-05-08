"""Auth dashboard — magic links livrés par le canal de chat + cookies de session.

Le freelance tape `/dashboard` dans Telegram (ou WhatsApp demain) → on crée un magic link
à usage unique (5 min) → il clique → on consomme le token, on pose un cookie de session
(30 jours), et on le redirige vers la page principale.

Aucun couplage à un canal en dur : la fonction `create_magic_link` prend un user_id et
un tenant_id, peu importe le canal qui les a fournis.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.dashboard import DashboardMagicLink, DashboardSession
from src.security.tokens import generate_token, hash_token

MAGIC_LINK_TTL = timedelta(minutes=5)
SESSION_TTL = timedelta(days=30)
COOKIE_NAME = "gary_dashboard_session"


async def create_magic_link(db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Génère un magic link à usage unique. Retourne l'URL complète à envoyer au user."""
    plaintext = generate_token()
    link = DashboardMagicLink(
        tenant_id=tenant_id,
        user_id=user_id,
        token_hash=hash_token(plaintext),
        expires_at=datetime.now(UTC) + MAGIC_LINK_TTL,
    )
    db.add(link)
    await db.commit()
    base = settings.dashboard_base_url.rstrip("/")
    return f"{base}/?token={plaintext}"


async def consume_magic_link(
    db: AsyncSession,
    plaintext_token: str,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Consomme un magic link. Retourne (tenant_id, user_id) si valide, sinon None.

    Invalidations : token inconnu, expiré, ou déjà consommé.
    """
    token_hash = hash_token(plaintext_token)
    stmt = select(DashboardMagicLink).where(DashboardMagicLink.token_hash == token_hash)
    link = (await db.execute(stmt)).scalar_one_or_none()
    if link is None:
        return None
    now = datetime.now(UTC)
    if link.consumed_at is not None or link.expires_at < now:
        return None
    link.consumed_at = now
    await db.commit()
    return link.tenant_id, link.user_id


async def create_session(db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """Crée une session web (cookie 30 jours). Retourne le cookie token en clair."""
    plaintext = generate_token()
    session_row = DashboardSession(
        tenant_id=tenant_id,
        user_id=user_id,
        cookie_token_hash=hash_token(plaintext),
        expires_at=datetime.now(UTC) + SESSION_TTL,
    )
    db.add(session_row)
    await db.commit()
    return plaintext


async def verify_session(
    db: AsyncSession,
    cookie_token: str | None,
) -> tuple[uuid.UUID, uuid.UUID] | None:
    """Vérifie un cookie de session. Retourne (tenant_id, user_id) si valide, sinon None."""
    if not cookie_token:
        return None
    stmt = select(DashboardSession).where(DashboardSession.cookie_token_hash == hash_token(cookie_token))
    session_row = (await db.execute(stmt)).scalar_one_or_none()
    if session_row is None:
        return None
    if session_row.expires_at < datetime.now(UTC):
        return None
    return session_row.tenant_id, session_row.user_id


async def delete_session(db: AsyncSession, cookie_token: str | None) -> None:
    """Supprime une session (logout). Idempotent si le cookie est inconnu."""
    if not cookie_token:
        return
    stmt = select(DashboardSession).where(DashboardSession.cookie_token_hash == hash_token(cookie_token))
    session_row = (await db.execute(stmt)).scalar_one_or_none()
    if session_row is not None:
        await db.delete(session_row)
        await db.commit()
