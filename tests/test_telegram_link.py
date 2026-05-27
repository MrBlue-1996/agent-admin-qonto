"""Tests pour la liaison d'un chat Telegram à un compte web existant (Phase 5.3).

Deux volets :
  - le code de liaison à usage unique (`src.telegram.linking`) ;
  - le handler `/start <code>` qui relie le telegram_user_id au User existant,
    et `/start` sans code qui renvoie vers l'inscription web.
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from src.models.tenant import Tenant, User
from src.telegram.handlers import handle_start
from src.telegram.linking import consume_link_code, create_link_code

pytestmark = pytest.mark.asyncio


def _factory_yielding(session):
    """Patch target for async_session_factory(): an async CM yielding `session`."""

    @asynccontextmanager
    async def _cm():
        yield session

    def _factory():
        return _cm()

    return _factory


def _start_update(telegram_user_id: int, first_name: str = "Alice", chat_id: int = 123):
    update = MagicMock()
    update.effective_user.id = telegram_user_id
    update.effective_user.first_name = first_name
    update.effective_chat.id = chat_id
    return update


def _context(args):
    context = MagicMock()
    context.args = args
    context.bot.send_message = AsyncMock()
    return context


async def _make_web_tenant(db) -> tuple[Tenant, User]:
    """Un compte né sur le web : Tenant + User sans Telegram."""
    tenant = Tenant(name="Acme", company="Acme", email="boss@acme.fr", onboarding_step="active")
    db.add(tenant)
    await db.flush()
    user = User(tenant_id=tenant.id, first_name="Alice", telegram_user_id=None)
    db.add(user)
    await db.commit()
    return tenant, user


async def test_create_and_consume_link_code_round_trip(db_session):
    tenant, user = await _make_web_tenant(db_session)

    code = await create_link_code(db_session, tenant.id, user.id)
    assert isinstance(code, str) and code

    assert await consume_link_code(db_session, code) == (tenant.id, user.id)


async def test_consume_unknown_code_returns_none(db_session):
    assert await consume_link_code(db_session, "does-not-exist") is None


async def test_link_code_is_single_use(db_session):
    tenant, user = await _make_web_tenant(db_session)
    code = await create_link_code(db_session, tenant.id, user.id)

    assert await consume_link_code(db_session, code) == (tenant.id, user.id)
    assert await consume_link_code(db_session, code) is None


async def test_expired_link_code_returns_none(db_session):
    from src.models.telegram_link import TelegramLinkCode

    tenant, user = await _make_web_tenant(db_session)
    code = await create_link_code(db_session, tenant.id, user.id)

    row = (await db_session.execute(select(TelegramLinkCode))).scalar_one()
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()

    assert await consume_link_code(db_session, code) is None


# ---------------------------------------------------------------------------
# /start <code> deep-link (handle_start)
# ---------------------------------------------------------------------------


async def test_start_with_code_links_telegram_and_greets(db_session):
    tenant, user = await _make_web_tenant(db_session)  # telegram NULL, active
    code = await create_link_code(db_session, tenant.id, user.id)

    update = _start_update(telegram_user_id=98765)
    context = _context([code])

    with patch("src.telegram.handlers.async_session_factory", _factory_yielding(db_session)):
        await handle_start(update, context)

    # The existing web User now carries the Telegram id.
    refreshed = (await db_session.execute(select(User).where(User.id == user.id))).scalar_one()
    assert refreshed.telegram_user_id == 98765

    text = context.bot.send_message.call_args.kwargs["text"]
    assert "Bienvenue" in text


async def test_start_with_invalid_code_warns_without_linking(db_session):
    update = _start_update(telegram_user_id=55501)
    context = _context(["nope-not-a-real-code"])

    with patch("src.telegram.handlers.async_session_factory", _factory_yielding(db_session)):
        await handle_start(update, context)

    # No User was created or linked for this unknown Telegram id.
    linked = (
        await db_session.execute(select(User).where(User.telegram_user_id == 55501))
    ).scalar_one_or_none()
    assert linked is None
    assert context.bot.send_message.await_count == 1


async def test_start_unknown_user_without_code_prompts_signup(db_session):
    update = _start_update(telegram_user_id=40404, first_name="Newcomer")
    context = _context([])

    with patch("src.telegram.handlers.async_session_factory", _factory_yielding(db_session)):
        await handle_start(update, context)

    # No tenant/user is created for a stranger arriving via Telegram.
    created = (
        await db_session.execute(select(User).where(User.telegram_user_id == 40404))
    ).scalar_one_or_none()
    assert created is None

    text = context.bot.send_message.call_args.kwargs["text"]
    assert "inscris" in text.lower()
