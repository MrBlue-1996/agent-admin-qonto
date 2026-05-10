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


def _collect_button_urls(call_args_list) -> list[str]:
    urls: list[str] = []
    for call in call_args_list:
        markup = call.kwargs.get("reply_markup")
        if markup is None:
            continue
        for row in markup.inline_keyboard:
            for btn in row:
                if btn.url:
                    urls.append(btn.url)
    return urls


@pytest.mark.asyncio
async def test_start_new_user_sends_stripe_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("new")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch(
            "src.telegram.handlers.create_checkout_session",
            new=AsyncMock(return_value="https://checkout.stripe.com/test"),
        ),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_start(update, context)

    urls = _collect_button_urls(context.bot.send_message.call_args_list)
    assert "https://checkout.stripe.com/test" in urls
    # The URL must be hidden behind a button — never pasted in the message text.
    texts = [call.kwargs["text"] for call in context.bot.send_message.call_args_list]
    assert all("checkout.stripe.com" not in t for t in texts)


@pytest.mark.asyncio
async def test_start_payment_pending_user_sends_stripe_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("payment_pending")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch(
            "src.telegram.handlers.create_checkout_session",
            new=AsyncMock(return_value="https://checkout.stripe.com/test"),
        ),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_start(update, context)

    urls = _collect_button_urls(context.bot.send_message.call_args_list)
    assert "https://checkout.stripe.com/test" in urls


@pytest.mark.asyncio
async def test_start_paid_user_sends_railway_link():
    update = _make_update()
    context = _make_context()
    tenant = _make_tenant("paid")
    user = MagicMock()
    mock_factory, mock_session = _mock_session_factory()

    # handle_start at "paid" looks up the ProxyConnection in DB to rotate its
    # token. The mock session has to return a proxy-shaped object whose
    # `scalar_one_or_none` is a sync method (otherwise AsyncMock makes it a
    # coroutine and the handler can't set attributes on it).
    fake_proxy = MagicMock()
    fake_proxy.shared_token_hash = "old_hash"
    fake_proxy.is_connected = False
    fake_result = MagicMock()
    fake_result.scalar_one_or_none.return_value = fake_proxy
    mock_session.execute = AsyncMock(return_value=fake_result)

    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    railway_button = InlineKeyboardMarkup([[InlineKeyboardButton("Deploy", url="https://railway.app/template/abc")]])
    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.async_session_factory", mock_factory),
        patch(
            "src.telegram.onboarding.build_railway_messages",
            new=AsyncMock(return_value=[("Deploie ton proxy:", railway_button), ("Add QONTO keys", None)]),
        ),
    ):
        await handle_start(update, context)

    urls = _collect_button_urls(context.bot.send_message.call_args_list)
    assert any("railway.app" in u for u in urls)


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


# ---------------------------------------------------------------------------
# Task 3: build_railway_messages
# ---------------------------------------------------------------------------

from src.models.proxy import ProxyConnection
from src.telegram.onboarding import build_railway_messages


@pytest.mark.asyncio
async def test_build_railway_messages_returns_instructions(db_session):
    from src.models.tenant import Tenant
    from src.security.tokens import hash_token

    tenant = Tenant(name="Test")
    db_session.add(tenant)
    await db_session.flush()

    proxy = ProxyConnection(
        tenant_id=tenant.id,
        shared_token_hash=hash_token("tok_abc123"),
        is_connected=False,
    )
    db_session.add(proxy)
    await db_session.commit()

    messages = await build_railway_messages(db_session, tenant.id, plaintext_token="tok_abc123")

    assert len(messages) == 2
    text0, markup0 = messages[0]
    text1, markup1 = messages[1]
    # First message carries the Railway deploy CTA; the URL is in the button, not the text.
    assert markup0 is not None
    button_url = markup0.inline_keyboard[0][0].url
    assert "tok_abc123" in button_url
    assert "railway" in button_url.lower()
    # Second message holds the env-var instructions, no button.
    assert markup1 is None
    assert "QONTO" in text1.upper()


# ---------------------------------------------------------------------------
# Task 3: checkout webhook creates ProxyConnection
# ---------------------------------------------------------------------------

from src.billing.webhooks import handle_stripe_webhook
from src.models.tenant import Tenant, User


@pytest.mark.asyncio
async def test_checkout_webhook_sets_paid_and_creates_proxy(db_session):
    tenant = Tenant(name="WebhookTest", onboarding_step="payment_pending")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=55555, first_name="WH", tenant_id=tenant.id)
    db_session.add(user)
    await db_session.commit()

    fake_event = MagicMock()
    fake_event.type = "checkout.session.completed"
    fake_event.data.object = {
        "metadata": {"telegram_user_id": "55555", "plan": "solo"},
        "customer": "cus_wh",
        "subscription": "sub_wh",
    }

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "paid"

    from sqlalchemy import select

    result = await db_session.execute(select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id))
    proxy = result.scalar_one_or_none()
    assert proxy is not None
    # SHA-256 hex is 64 chars; we just check it's a non-trivial hash and not the plaintext.
    assert len(proxy.shared_token_hash) == 64


# ---------------------------------------------------------------------------
# Task 3: send_onboarding_messages
# ---------------------------------------------------------------------------

from src.telegram.onboarding import send_onboarding_messages


@pytest.mark.asyncio
async def test_send_onboarding_messages_sends_three_messages():
    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()
    mock_session = AsyncMock()

    with patch(
        "src.telegram.onboarding.build_railway_messages",
        new=AsyncMock(return_value=[("msg1", None), ("msg2", None)]),
    ):
        await send_onboarding_messages(mock_bot, mock_session, uuid.uuid4(), chat_id=123, plaintext_token="tok_test")

    calls = mock_bot.send_message.call_args_list
    assert len(calls) == 3
    assert "Paiement" in calls[0].kwargs["text"]


@pytest.mark.asyncio
async def test_proxy_first_connection_activates_tenant(db_session):
    from src.telegram.onboarding import activate_tenant_on_proxy_connect

    tenant = Tenant(name="ProxyTest", onboarding_step="paid")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=77777, first_name="Proxy", tenant_id=tenant.id)
    db_session.add(user)
    proxy = ProxyConnection(tenant_id=tenant.id, shared_token_hash="hash_proxy", is_connected=False)
    db_session.add(proxy)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await activate_tenant_on_proxy_connect(db_session, str(tenant.id), mock_bot)

    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "active"
    # 3 messages depuis tranche 6 : "Connect" + mention dashboard + profile prompt.
    assert mock_bot.send_message.call_count == 3
    calls = mock_bot.send_message.call_args_list
    assert "Connect" in calls[0].kwargs["text"]
    assert "dashboard" in calls[1].kwargs["text"].lower()
    assert "activité" in calls[2].kwargs["text"]


@pytest.mark.asyncio
async def test_proxy_connection_ignores_already_active(db_session):
    from src.telegram.onboarding import activate_tenant_on_proxy_connect

    tenant = Tenant(name="Already", onboarding_step="active")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=88888, first_name="Active", tenant_id=tenant.id)
    db_session.add(user)
    proxy = ProxyConnection(tenant_id=tenant.id, shared_token_hash="hash_active", is_connected=True)
    db_session.add(proxy)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await activate_tenant_on_proxy_connect(db_session, str(tenant.id), mock_bot)

    mock_bot.send_message.assert_not_called()


# ---------------------------------------------------------------------------
# Task 5: schedule_setup_reminder
# ---------------------------------------------------------------------------

from src.telegram.onboarding import schedule_setup_reminder


@pytest.mark.asyncio
async def test_reminder_fires_when_still_paid(db_session):
    tenant = Tenant(name="Remind", onboarding_step="paid")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=66666, first_name="Lazy", tenant_id=tenant.id)
    db_session.add(user)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await schedule_setup_reminder(db_session, tenant.id, mock_bot, delay_seconds=0)

    mock_bot.send_message.assert_called_once()
    assert "proxy" in mock_bot.send_message.call_args.kwargs["text"].lower()


@pytest.mark.asyncio
async def test_reminder_skipped_when_already_active(db_session):
    tenant = Tenant(name="Fast", onboarding_step="active")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=44444, first_name="Quick", tenant_id=tenant.id)
    db_session.add(user)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await schedule_setup_reminder(db_session, tenant.id, mock_bot, delay_seconds=0)

    mock_bot.send_message.assert_not_called()


# ---------------------------------------------------------------------------
# Task 6: Gate handlers for non-active tenants
# ---------------------------------------------------------------------------

from src.telegram.handlers import handle_message


@pytest.mark.asyncio
async def test_handle_message_blocked_for_paid_user():
    update = _make_update()
    update.message = MagicMock()
    update.message.text = "Cree un devis"
    context = _make_context()
    tenant = _make_tenant("paid")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value="should not run")) as mock_agent,
        patch("src.telegram.handlers.async_session_factory", mock_factory),
    ):
        await handle_message(update, context)

    mock_agent.assert_not_called()
    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "proxy" in call_kwargs["text"].lower() or "/start" in call_kwargs["text"]


@pytest.mark.asyncio
async def test_handle_message_allowed_for_active_user():
    update = _make_update()
    update.message = MagicMock()
    update.message.text = "Bonjour"
    context = _make_context()
    tenant = _make_tenant("active")
    user = MagicMock()
    mock_factory, _ = _mock_session_factory()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value="Reponse")) as mock_agent,
        patch("src.telegram.handlers.async_session_factory", mock_factory),
        patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=False)),
    ):
        await handle_message(update, context)

    mock_agent.assert_called_once()


# ---------------------------------------------------------------------------
# Issue #54: Onboarding business description flow
# ---------------------------------------------------------------------------

from src.telegram.onboarding import (
    PROFILE_PROMPT,
    activate_tenant_on_proxy_connect,
    is_skip_response,
)


class TestProfilePromptOnActivation:
    @pytest.mark.asyncio
    async def test_sends_profile_prompt_on_activation(self):
        bot = MagicMock()
        bot.send_message = AsyncMock()
        session = AsyncMock()

        tenant = MagicMock()
        tenant.onboarding_step = "paid"

        user = MagicMock()
        user.telegram_user_id = 42

        tenant_result = MagicMock()
        tenant_result.scalar_one_or_none.return_value = tenant
        user_result = MagicMock()
        user_result.scalar_one_or_none.return_value = user
        profile_result = MagicMock()
        profile_result.scalar_one_or_none.return_value = None

        session.execute = AsyncMock(side_effect=[tenant_result, user_result, profile_result])
        session.flush = AsyncMock()
        session.commit = AsyncMock()

        await activate_tenant_on_proxy_connect(session, str(FAKE_TENANT_ID), bot)

        # 3 messages depuis tranche 6 : "operationnel" + dashboard + profile prompt.
        assert bot.send_message.call_count == 3
        calls = bot.send_message.call_args_list
        assert "operationnel" in calls[0].kwargs["text"]
        assert "dashboard" in calls[1].kwargs["text"].lower()
        assert calls[2].kwargs["text"] == PROFILE_PROMPT

    @pytest.mark.asyncio
    async def test_no_profile_prompt_when_already_prompted(self):
        bot = MagicMock()
        bot.send_message = AsyncMock()
        session = AsyncMock()

        tenant = MagicMock()
        tenant.onboarding_step = "paid"

        user = MagicMock()
        user.telegram_user_id = 42

        profile = MagicMock()
        profile.profile_prompted = True

        tenant_result = MagicMock()
        tenant_result.scalar_one_or_none.return_value = tenant
        user_result = MagicMock()
        user_result.scalar_one_or_none.return_value = user
        profile_result = MagicMock()
        profile_result.scalar_one_or_none.return_value = profile

        session.execute = AsyncMock(side_effect=[tenant_result, user_result, profile_result])
        session.commit = AsyncMock()

        await activate_tenant_on_proxy_connect(session, str(FAKE_TENANT_ID), bot)

        # 2 messages depuis tranche 6 : "operationnel" + dashboard. Pas de
        # profile prompt car déjà prompté.
        assert bot.send_message.call_count == 2
        calls = bot.send_message.call_args_list
        assert "operationnel" in calls[0].kwargs["text"]
        assert "dashboard" in calls[1].kwargs["text"].lower()


class TestHandleMessageProfileFlow:
    @pytest.mark.asyncio
    async def test_skip_response_sets_prompted_with_no_profile(self):
        update = _make_update()
        update.message = MagicMock()
        update.message.text = "plus tard"
        context = _make_context()
        tenant = _make_tenant("active")
        user = MagicMock()
        mock_factory, mock_session = _mock_session_factory()

        with (
            patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
            patch("src.telegram.handlers.async_session_factory", mock_factory),
            patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=True)),
            patch("src.telegram.handlers.save_profile", new=AsyncMock()) as mock_save,
        ):
            await handle_message(update, context)

        mock_save.assert_called_once_with(mock_session, FAKE_TENANT_ID, None)
        assert "passe" in context.bot.send_message.call_args.kwargs["text"]

    @pytest.mark.asyncio
    async def test_business_description_triggers_extraction_and_save(self):
        update = _make_update()
        update.message = MagicMock()
        update.message.text = "Je suis développeur freelance à Paris"
        context = _make_context()
        tenant = _make_tenant("active")
        user = MagicMock()
        mock_factory, mock_session = _mock_session_factory()

        extracted = {"activite": "développeur freelance", "localisation": "Paris"}

        with (
            patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
            patch("src.telegram.handlers.async_session_factory", mock_factory),
            patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=True)),
            patch("src.telegram.handlers.extract_profile", new=AsyncMock(return_value=extracted)) as mock_extract,
            patch("src.telegram.handlers.save_profile", new=AsyncMock()) as mock_save,
        ):
            await handle_message(update, context)

        mock_extract.assert_called_once_with(
            "Je suis développeur freelance à Paris", tenant_id=FAKE_TENANT_ID
        )
        mock_save.assert_called_once_with(mock_session, FAKE_TENANT_ID, extracted)
        assert "Merci" in context.bot.send_message.call_args.kwargs["text"]

    @pytest.mark.asyncio
    async def test_profile_already_prompted_goes_to_agent(self):
        update = _make_update()
        update.message = MagicMock()
        update.message.text = "Fais-moi un devis"
        context = _make_context()
        tenant = _make_tenant("active")
        user = MagicMock()
        mock_factory, _ = _mock_session_factory()

        with (
            patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(tenant, user))),
            patch("src.telegram.handlers.async_session_factory", mock_factory),
            patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=False)),
            patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value="Voici ton devis")) as mock_agent,
        ):
            await handle_message(update, context)

        mock_agent.assert_called_once()
        assert context.bot.send_message.call_args.kwargs["text"] == "Voici ton devis"


class TestIsSkipResponse:
    @pytest.mark.parametrize("text", ["plus tard", "Plus tard", "PLUS TARD", " plus tard "])
    def test_skip_variants(self, text):
        assert is_skip_response(text) is True

    @pytest.mark.parametrize("text", ["non", "Non", "NON"])
    def test_non_variants(self, text):
        assert is_skip_response(text) is True

    @pytest.mark.parametrize("text", ["pas maintenant", "Pas maintenant"])
    def test_pas_maintenant_variants(self, text):
        assert is_skip_response(text) is True

    @pytest.mark.parametrize("text", ["oui", "Je suis freelance", "peut-être plus tard"])
    def test_non_skip(self, text):
        assert is_skip_response(text) is False
