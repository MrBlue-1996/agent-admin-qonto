"""Cycle de vie des tokens OAuth Qonto : refresh rotatif sûr sous concurrence.

`get_valid_access_token` renvoie un access_token valide, en rafraîchissant si
besoin. Sûr sous concurrence via deux verrous complémentaires :
  - un `asyncio.Lock` par tenant → sérialise les coroutines d'un même process
    (mirroir de WSManager._lock_for) ;
  - `SELECT ... FOR UPDATE` → verrou ligne Postgres, sérialise entre process.
Le refresh est rotatif : le nouveau refresh_token remplace l'ancien. On ne
logue JAMAIS un token déchiffré.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.db import async_session_factory
from src.models.qonto_oauth import QontoOAuthToken
from src.qonto import oauth
from src.qonto.oauth import OAuthError, TokenResponse
from src.security.encryption import decrypt, encrypt

logger = logging.getLogger(__name__)

# Marge avant l'expiration réelle : on rafraîchit un peu en avance pour ne
# jamais présenter un token qui expire pendant l'appel Qonto qui suit.
_EXPIRY_MARGIN = timedelta(seconds=60)

_locks: dict[str, asyncio.Lock] = {}


def _lock_for(tenant_id: uuid.UUID) -> asyncio.Lock:
    key = str(tenant_id)
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


def _aware(dt: datetime) -> datetime:
    """Rends une datetime tz-aware (SQLite renvoie du naïf, Postgres du aware)."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _expiries(token: TokenResponse) -> tuple[datetime, datetime | None]:
    now = datetime.now(UTC)
    access_exp = now + timedelta(seconds=token.expires_in)
    refresh_exp = (
        now + timedelta(seconds=token.refresh_token_expires_in)
        if token.refresh_token_expires_in is not None
        else None
    )
    return access_exp, refresh_exp


async def get_valid_access_token(tenant_id: uuid.UUID) -> str | None:
    async with _lock_for(tenant_id):
        async with async_session_factory() as session:
            row = (
                await session.execute(
                    select(QontoOAuthToken).where(QontoOAuthToken.tenant_id == tenant_id).with_for_update()
                )
            ).scalar_one_or_none()
            if row is None:
                return None

            now = datetime.now(UTC)
            if _aware(row.access_token_expires_at) - now > _EXPIRY_MARGIN:
                return decrypt(row.access_token_encrypted)

            try:
                refreshed = await oauth.refresh(decrypt(row.refresh_token_encrypted))
            except OAuthError as exc:
                logger.error(
                    "Refresh Qonto refusé pour tenant %s (%s) — token supprimé, reconnexion requise",
                    tenant_id,
                    exc.error,
                )
                await session.delete(row)
                await session.commit()
                return None
            except Exception:
                logger.exception("Refresh Qonto: erreur transitoire pour tenant %s", tenant_id)
                return None

            access_exp, refresh_exp = _expiries(refreshed)
            row.access_token_encrypted = encrypt(refreshed.access_token)
            row.refresh_token_encrypted = encrypt(refreshed.refresh_token)
            row.access_token_expires_at = access_exp
            if refresh_exp is not None:
                row.refresh_token_expires_at = refresh_exp
            if refreshed.scope:
                row.scope = refreshed.scope
            await session.commit()
            return refreshed.access_token


async def store_initial_tokens(
    tenant_id: uuid.UUID, token: TokenResponse, qonto_subject: str | None
) -> None:
    async with _lock_for(tenant_id):
        async with async_session_factory() as session:
            row = (
                await session.execute(
                    select(QontoOAuthToken).where(QontoOAuthToken.tenant_id == tenant_id).with_for_update()
                )
            ).scalar_one_or_none()
            access_exp, refresh_exp = _expiries(token)
            if row is None:
                row = QontoOAuthToken(tenant_id=tenant_id)
                session.add(row)
            row.access_token_encrypted = encrypt(token.access_token)
            row.refresh_token_encrypted = encrypt(token.refresh_token)
            row.access_token_expires_at = access_exp
            row.refresh_token_expires_at = refresh_exp
            row.qonto_subject = qonto_subject
            row.scope = token.scope
            await session.commit()
