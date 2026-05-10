"""Auth admin — email + mot de passe, sessions séparées des sessions clients.

Le mot de passe admin est stocké hashé via `hashlib.scrypt` (stdlib, pas de
nouvelle dépendance). Format encodé : `scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>`.
Génération : `python scripts/admin_password.py <mot-de-passe>`.

Sessions admin :
- Cookie distinct (`gary_admin_session`) du cookie dashboard client.
- Table `admin_sessions` dédiée, sans lien vers `tenants` ni `users`.
- TTL 30 jours, alignement avec le dashboard.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.admin_session import AdminSession

logger = logging.getLogger(__name__)

ADMIN_COOKIE_NAME = "gary_admin_session"
ADMIN_SESSION_TTL = timedelta(days=30)

# Paramètres scrypt — coût raisonnable, < 100 ms par check sur un VPS modeste.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_DK_LEN = 32
_SALT_LEN = 16


def hash_password(plaintext: str) -> str:
    """Produit un hash scrypt encodé en `scrypt$n$r$p$salt_b64$hash_b64`."""
    salt = secrets.token_bytes(_SALT_LEN)
    derived = hashlib.scrypt(
        plaintext.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DK_LEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(derived).decode("ascii")
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${hash_b64}"


def verify_password(plaintext: str, stored: str) -> bool:
    """Compare le mot de passe en clair au hash stocké. Retourne False sur format invalide."""
    if not stored or not plaintext:
        return False
    try:
        scheme, n_str, r_str, p_str, salt_b64, hash_b64 = stored.split("$", 5)
    except ValueError:
        logger.warning("admin auth: ADMIN_PASSWORD_HASH has invalid format")
        return False
    if scheme != "scrypt":
        logger.warning("admin auth: unsupported hash scheme %r", scheme)
        return False
    try:
        n = int(n_str)
        r = int(r_str)
        p = int(p_str)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except (ValueError, TypeError):
        logger.warning("admin auth: malformed scrypt parameters")
        return False
    derived = hashlib.scrypt(
        plaintext.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def _hash_cookie(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


async def authenticate_admin(email: str, password: str) -> bool:
    """Compare email + mot de passe aux valeurs configurées dans .env.

    Retourne True ssi (admin_email + admin_password_hash sont configurés)
    ET (email match insensible à la casse) ET (password match scrypt).
    """
    if not settings.admin_email or not settings.admin_password_hash:
        return False
    expected = settings.admin_email.strip().lower()
    given = (email or "").strip().lower()
    if not hmac.compare_digest(expected, given):
        # Hash quand même pour ne pas leaker via timing si l'email est faux
        verify_password(password, settings.admin_password_hash)
        return False
    return verify_password(password, settings.admin_password_hash)


async def create_admin_session(db: AsyncSession) -> str:
    """Crée une session admin, retourne le cookie token en clair."""
    plaintext = secrets.token_urlsafe(32)
    row = AdminSession(
        cookie_token_hash=_hash_cookie(plaintext),
        expires_at=datetime.now(UTC) + ADMIN_SESSION_TTL,
    )
    db.add(row)
    await db.commit()
    return plaintext


async def verify_admin_session(db: AsyncSession, cookie_token: str | None) -> bool:
    if not cookie_token:
        return False
    stmt = select(AdminSession).where(
        AdminSession.cookie_token_hash == _hash_cookie(cookie_token)
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None:
        return False
    if row.expires_at < datetime.now(UTC):
        return False
    return True


async def delete_admin_session(db: AsyncSession, cookie_token: str | None) -> None:
    if not cookie_token:
        return
    stmt = select(AdminSession).where(
        AdminSession.cookie_token_hash == _hash_cookie(cookie_token)
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is not None:
        await db.delete(row)
        await db.commit()


async def require_admin(db: AsyncSession, cookie_token: str | None) -> None:
    """Lève 401 si pas de session admin valide."""
    if not await verify_admin_session(db, cookie_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentification admin requise.",
        )


__all__ = [
    "ADMIN_COOKIE_NAME",
    "ADMIN_SESSION_TTL",
    "authenticate_admin",
    "create_admin_session",
    "delete_admin_session",
    "hash_password",
    "require_admin",
    "verify_admin_session",
    "verify_password",
]
