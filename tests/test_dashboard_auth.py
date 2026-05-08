"""Tests pour le module d'auth du dashboard."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard import auth as dash_auth
from src.models import DashboardMagicLink, DashboardSession, Tenant, User


async def _seed_tenant(db: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    tenant = Tenant(name="Test Co", onboarding_step="active")
    db.add(tenant)
    await db.flush()
    user = User(telegram_user_id=42, first_name="Bob", tenant_id=tenant.id)
    db.add(user)
    await db.commit()
    return tenant.id, user.id


@pytest.mark.asyncio
async def test_create_magic_link_returns_url_with_token(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dash_auth.settings, "dashboard_base_url", "https://dashboard.example.test/")
    tenant_id, user_id = await _seed_tenant(db_session)

    url = await dash_auth.create_magic_link(db_session, tenant_id, user_id)

    assert url.startswith("https://dashboard.example.test/?token=")
    token = url.split("token=", 1)[1]
    assert len(token) > 20

    rows = (await db_session.execute(select(DashboardMagicLink))).scalars().all()
    assert len(rows) == 1
    assert rows[0].consumed_at is None
    assert rows[0].expires_at > datetime.now(UTC)


@pytest.mark.asyncio
async def test_consume_magic_link_returns_ids_and_marks_consumed(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dash_auth.settings, "dashboard_base_url", "https://dashboard.example.test/")
    tenant_id, user_id = await _seed_tenant(db_session)
    url = await dash_auth.create_magic_link(db_session, tenant_id, user_id)
    token = url.split("token=", 1)[1]

    consumed = await dash_auth.consume_magic_link(db_session, token)

    assert consumed == (tenant_id, user_id)
    rows = (await db_session.execute(select(DashboardMagicLink))).scalars().all()
    assert rows[0].consumed_at is not None


@pytest.mark.asyncio
async def test_consume_magic_link_twice_fails(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dash_auth.settings, "dashboard_base_url", "https://dashboard.example.test/")
    tenant_id, user_id = await _seed_tenant(db_session)
    url = await dash_auth.create_magic_link(db_session, tenant_id, user_id)
    token = url.split("token=", 1)[1]

    first = await dash_auth.consume_magic_link(db_session, token)
    second = await dash_auth.consume_magic_link(db_session, token)

    assert first is not None
    assert second is None


@pytest.mark.asyncio
async def test_consume_unknown_token_fails(db_session: AsyncSession) -> None:
    result = await dash_auth.consume_magic_link(db_session, "not-a-real-token")
    assert result is None


@pytest.mark.asyncio
async def test_consume_expired_link_fails(db_session: AsyncSession) -> None:
    tenant_id, user_id = await _seed_tenant(db_session)
    from src.security.tokens import generate_token, hash_token

    plaintext = generate_token()
    expired = DashboardMagicLink(
        tenant_id=tenant_id,
        user_id=user_id,
        token_hash=hash_token(plaintext),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(expired)
    await db_session.commit()

    result = await dash_auth.consume_magic_link(db_session, plaintext)
    assert result is None


@pytest.mark.asyncio
async def test_session_create_verify_delete_round_trip(db_session: AsyncSession) -> None:
    tenant_id, user_id = await _seed_tenant(db_session)

    cookie = await dash_auth.create_session(db_session, tenant_id, user_id)
    verified = await dash_auth.verify_session(db_session, cookie)
    assert verified == (tenant_id, user_id)

    await dash_auth.delete_session(db_session, cookie)
    rows = (await db_session.execute(select(DashboardSession))).scalars().all()
    assert rows == []

    after = await dash_auth.verify_session(db_session, cookie)
    assert after is None


@pytest.mark.asyncio
async def test_verify_session_with_no_cookie_returns_none(db_session: AsyncSession) -> None:
    assert await dash_auth.verify_session(db_session, None) is None
    assert await dash_auth.verify_session(db_session, "") is None


@pytest.mark.asyncio
async def test_verify_expired_session_returns_none(db_session: AsyncSession) -> None:
    tenant_id, user_id = await _seed_tenant(db_session)
    from src.security.tokens import generate_token, hash_token

    plaintext = generate_token()
    expired = DashboardSession(
        tenant_id=tenant_id,
        user_id=user_id,
        cookie_token_hash=hash_token(plaintext),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    db_session.add(expired)
    await db_session.commit()

    assert await dash_auth.verify_session(db_session, plaintext) is None
