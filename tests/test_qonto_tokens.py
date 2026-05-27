import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.config import settings
from src.models import Base
from src.models.qonto_oauth import QontoOAuthToken
from src.models.tenant import Tenant
from src.qonto import oauth, tokens
from src.qonto.oauth import OAuthError, TokenResponse
from src.security.encryption import decrypt, encrypt

_DB_URL = os.environ.get("DATABASE_URL", "postgresql+asyncpg://agent_qonto:agent_qonto@localhost:5432/agent_qonto")


@pytest.fixture
async def token_db(monkeypatch):
    """Engine isolé (NullPool) + schéma, et tokens.async_session_factory pointé dessus.

    tokens.py ouvre ses propres sessions : on lui donne un engine dédié pour
    éviter que le pool global garde des plans en cache après le drop/create
    inter-tests (sinon asyncpg lève sur des OID de tables disparues).
    """
    monkeypatch.setattr(settings, "qonto_encryption_key", Fernet.generate_key().decode())
    engine = create_async_engine(_DB_URL, poolclass=NullPool)
    is_postgres = _DB_URL.startswith("postgresql")
    async with engine.begin() as conn:
        if is_postgres:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(tokens, "async_session_factory", factory)
    yield factory
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


async def _seed(factory, tenant_id, *, access_exp, refresh="old-refresh", access="stored-access"):
    async with factory() as s:
        s.add(Tenant(id=tenant_id, name="T"))
        await s.flush()
        s.add(
            QontoOAuthToken(
                tenant_id=tenant_id,
                access_token_encrypted=encrypt(access),
                refresh_token_encrypted=encrypt(refresh),
                access_token_expires_at=access_exp,
                refresh_token_expires_at=datetime.now(UTC) + timedelta(days=90),
            )
        )
        await s.commit()


async def test_returns_none_when_no_token_row(token_db):
    assert await tokens.get_valid_access_token(uuid.uuid4()) is None


async def test_returns_stored_token_when_still_valid(token_db, monkeypatch):
    tid = uuid.uuid4()
    await _seed(token_db, tid, access_exp=datetime.now(UTC) + timedelta(hours=1))

    async def boom(_):
        raise AssertionError("refresh ne doit PAS être appelé pour un token valide")

    monkeypatch.setattr(oauth, "refresh", boom)
    assert await tokens.get_valid_access_token(tid) == "stored-access"


async def test_refreshes_expired_token_and_rotates_refresh(token_db, monkeypatch):
    tid = uuid.uuid4()
    await _seed(token_db, tid, access_exp=datetime.now(UTC) - timedelta(minutes=5))

    async def fake(refresh_token):
        assert refresh_token == "old-refresh"
        return TokenResponse(access_token="new-access", refresh_token="new-refresh", expires_in=3600)

    monkeypatch.setattr(oauth, "refresh", fake)
    assert await tokens.get_valid_access_token(tid) == "new-access"

    async with token_db() as s:
        row = (await s.execute(select(QontoOAuthToken).where(QontoOAuthToken.tenant_id == tid))).scalar_one()
        assert decrypt(row.access_token_encrypted) == "new-access"
        assert decrypt(row.refresh_token_encrypted) == "new-refresh"  # ancien jeté


async def test_concurrent_calls_refresh_only_once(token_db, monkeypatch):
    tid = uuid.uuid4()
    await _seed(token_db, tid, access_exp=datetime.now(UTC) - timedelta(minutes=5))
    calls = {"n": 0}

    async def fake(_):
        calls["n"] += 1
        await asyncio.sleep(0.05)  # laisse les autres coroutines s'empiler sur le verrou
        return TokenResponse(access_token="fresh", refresh_token="fresh-ref", expires_in=3600)

    monkeypatch.setattr(oauth, "refresh", fake)
    results = await asyncio.gather(*[tokens.get_valid_access_token(tid) for _ in range(5)])
    assert calls["n"] == 1
    assert results == ["fresh"] * 5


async def test_invalid_grant_returns_none_and_removes_row(token_db, monkeypatch):
    tid = uuid.uuid4()
    await _seed(token_db, tid, access_exp=datetime.now(UTC) - timedelta(minutes=5))

    async def fake(_):
        raise OAuthError("invalid_grant", "expired")

    monkeypatch.setattr(oauth, "refresh", fake)
    assert await tokens.get_valid_access_token(tid) is None

    async with token_db() as s:
        row = (
            await s.execute(select(QontoOAuthToken).where(QontoOAuthToken.tenant_id == tid))
        ).scalar_one_or_none()
        assert row is None


async def test_store_initial_tokens_upserts(token_db):
    tid = uuid.uuid4()
    async with token_db() as s:
        s.add(Tenant(id=tid, name="T"))
        await s.commit()

    await tokens.store_initial_tokens(
        tid, TokenResponse(access_token="a1", refresh_token="r1", expires_in=3600, scope="client.read"), "sub-1"
    )
    await tokens.store_initial_tokens(tid, TokenResponse(access_token="a2", refresh_token="r2", expires_in=3600), "sub-1")

    async with token_db() as s:
        rows = (await s.execute(select(QontoOAuthToken).where(QontoOAuthToken.tenant_id == tid))).scalars().all()
        assert len(rows) == 1
        assert decrypt(rows[0].access_token_encrypted) == "a2"
        assert rows[0].qonto_subject == "sub-1"
