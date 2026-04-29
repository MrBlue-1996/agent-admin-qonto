import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from src.telegram.auth import get_or_create_tenant
from src.telegram.handlers import handle_start

FAKE_TENANT_ID = uuid.uuid4()


@pytest.mark.asyncio
async def test_new_tenant_has_onboarding_step_new(db_session):
    tenant, user = await get_or_create_tenant(db_session, telegram_user_id=99999, first_name="Onboard")
    assert tenant.onboarding_step == "new"


def _make_update(user_id=42, first_name="Alice", chat_id=123):
    update = MagicMock()
    update.effective_user.id = user_id
    update.effective_user.first_name = first_name
    update.effective_chat.id = chat_id
    return update


def _make_context():
    context = MagicMock()
    context.bot.send_message = AsyncMock()
    return context


def _make_tenant(onboarding_step="new"):
    tenant = MagicMock()
    tenant.id = FAKE_TENANT_ID
    tenant.onboarding_step = onboarding_step
    return tenant


def _mock_session_factory():
    mock_factory = MagicMock()
    mock_session = AsyncMock()
    mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
    mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return mock_factory, mock_session


@pytest.mark.asyncio
async def test_start_new_user_sends_stripe_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("new")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.create_checkout_session", new=AsyncMock(return_value="https://checkout.stripe.com/test")),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_start(update, context)

    call_args_list = context.bot.send_message.call_args_list
    texts = [call.kwargs["text"] for call in call_args_list]
    combined = " ".join(texts)
    assert "checkout.stripe.com" in combined


@pytest.mark.asyncio
async def test_start_payment_pending_user_sends_stripe_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("payment_pending")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.create_checkout_session", new=AsyncMock(return_value="https://checkout.stripe.com/test")),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_start(update, context)

    call_args_list = context.bot.send_message.call_args_list
    texts = [call.kwargs["text"] for call in call_args_list]
    combined = " ".join(texts)
    assert "checkout.stripe.com" in combined


@pytest.mark.asyncio
async def test_start_paid_user_sends_railway_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("paid")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
        patch("src.telegram.onboarding.build_railway_messages", new=AsyncMock(return_value=["Deploy: railway.app/...", "Add QONTO keys"])),
    ):
        await handle_start(update, context)

    call_args_list = context.bot.send_message.call_args_list
    texts = [call.kwargs["text"] for call in call_args_list]
    combined = " ".join(texts)
    assert "railway" in combined.lower()


@pytest.mark.asyncio
async def test_start_active_user_sends_welcome():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("active")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_start(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "Bienvenue" in call_kwargs["text"]
