# Onboarding guide Telegram — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the complete onboarding flow: `/start` → Stripe Checkout → Railway one-click deploy → proxy ping → first vocal prompt.

**Architecture:** Add `onboarding_step` state machine to Tenant model. `/start` routes by state. Stripe webhook triggers Telegram messages + generates Railway deploy URL with pre-filled tokens. WebSocket server detects first proxy connection and activates the tenant. One-shot 1h reminder for incomplete setup. Handler gate blocks non-active tenants.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2.0, python-telegram-bot, stripe, secrets (token generation)

**Security notes:**
- `shared_token` is generated with `secrets.token_urlsafe(32)` and embedded in the Railway template URL sent via Telegram. Threat model: if someone compromises the Telegram account, they already have full access. Token is per-tenant and revocable.
- Token comparison in WebSocket server uses `secrets.compare_digest()` to prevent timing attacks.
- `telegram_user_id` is used as `chat_id` for private chats (bot-to-user DMs). This is valid for Telegram private chats.

---

## File Structure

```
src/
├── models/
│   └── tenant.py              # Modify: add onboarding_step column
├── telegram/
│   ├── handlers.py            # Modify: rewrite handle_start, add gate
│   └── onboarding.py          # Create: onboarding message builders + reminder task
├── billing/
│   └── webhooks.py            # Modify: post-checkout triggers onboarding flow
├── websocket/
│   └── server.py              # Modify: detect first proxy connection → activate tenant, use secrets.compare_digest
├── config.py                  # Modify: add railway_template_url setting
tests/
├── test_onboarding.py         # Create: all onboarding tests
├── test_telegram_handlers.py  # Modify: update mocks for onboarding_step
```

Note: `src/telegram/auth.py` is NOT modified — the `onboarding_step` column default (`"new"`) is handled by SQLAlchemy at the model level.

---

## Task 1: Add `onboarding_step` to Tenant model (#41)

**Files:**
- Modify: `src/models/tenant.py`
- Test: `tests/test_onboarding.py`

- [ ] **Step 1: Write failing test for onboarding_step default**

```python
# tests/test_onboarding.py
import pytest
from src.telegram.auth import get_or_create_tenant


@pytest.mark.asyncio
async def test_new_tenant_has_onboarding_step_new(db_session):
    tenant, user = await get_or_create_tenant(db_session, telegram_user_id=99999, first_name="Onboard")
    assert tenant.onboarding_step == "new"
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_new_tenant_has_onboarding_step_new -v`
Expected: FAIL — `AttributeError: 'Tenant' object has no attribute 'onboarding_step'`

- [ ] **Step 3: Add onboarding_step to Tenant model**

In `src/models/tenant.py`, add the `onboarding_step` field to the `Tenant` class:

```python
class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    onboarding_step: Mapped[str] = mapped_column(String(30), default="new")

    users: Mapped[list["User"]] = relationship("User", back_populates="tenant")
```

- [ ] **Step 4: Run test — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_new_tenant_has_onboarding_step_new -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/models/tenant.py tests/test_onboarding.py
git commit -m "feat: add onboarding_step to Tenant model (#41)"
```

---

## Task 2: Rewrite `/start` to route by onboarding state (#41)

**Files:**
- Modify: `src/telegram/handlers.py`
- Modify: `src/config.py`
- Modify: `tests/test_telegram_handlers.py`
- Test: `tests/test_onboarding.py`

- [ ] **Step 1: Add `railway_template_url` to config**

In `src/config.py`, add to the `Settings` class:

```python
railway_template_url: str = "https://railway.app/template/agent-qonto"
```

- [ ] **Step 2: Write failing tests for each /start state**

```python
# tests/test_onboarding.py (append)
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from src.telegram.handlers import handle_start

FAKE_TENANT_ID = uuid.uuid4()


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
    """Return a patched async_session_factory context manager."""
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
```

- [ ] **Step 3: Run tests — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "start"`
Expected: FAIL

- [ ] **Step 4: Rewrite handle_start in handlers.py**

Replace the existing `handle_start` function in `src/telegram/handlers.py`:

```python
from src.billing.stripe_checkout import create_checkout_session


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_chat:
        return

    chat_id = update.effective_chat.id
    first_name = update.effective_user.first_name or "inconnu"

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            first_name,
        )

        step = tenant.onboarding_step

        if step in ("new", "payment_pending"):
            if step == "new":
                tenant.onboarding_step = "payment_pending"
                await session.commit()

            checkout_url = await create_checkout_session(update.effective_user.id)
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Je suis ton assistant Qonto.",
            )
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Pour commencer, active ton abonnement ici :\n{checkout_url}",
            )

        elif step == "paid":
            from src.telegram.onboarding import build_railway_messages

            messages = await build_railway_messages(session, tenant.id)
            for msg in messages:
                await context.bot.send_message(chat_id=chat_id, text=msg)

        elif step == "active":
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Ton assistant Qonto est pret. Envoie-moi un message texte ou vocal.",
            )
```

- [ ] **Step 5: Run onboarding tests — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "start"`
Expected: PASS

- [ ] **Step 6: Fix existing handle_start tests in test_telegram_handlers.py**

The existing `test_start_*` tests will fail because `handle_start` now uses `async_session_factory` and `get_or_create_tenant`. Update `tests/test_telegram_handlers.py`:

1. Update `_make_fake_tenant()` to include `onboarding_step`:

```python
def _make_fake_tenant():
    tenant = MagicMock()
    tenant.id = FAKE_TENANT_ID
    tenant.onboarding_step = "active"
    return tenant
```

2. Update the 3 `test_start_*` tests to patch `async_session_factory` and `get_or_create_tenant`:

```python
@pytest.mark.asyncio
async def test_start_sends_welcome() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Test"
    update.effective_user.id = 42
    update.effective_chat.id = 123
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        await handle_start(update, context)

    context.bot.send_message.assert_called_once()
    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "Bienvenue" in call_kwargs["text"]
    assert "Test" in call_kwargs["text"]


@pytest.mark.asyncio
async def test_start_sends_to_correct_chat() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Alice"
    update.effective_user.id = 7
    update.effective_chat.id = 456
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        await handle_start(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert call_kwargs["chat_id"] == 456


@pytest.mark.asyncio
async def test_start_welcome_contains_assistant_mention() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Bob"
    update.effective_user.id = 99
    update.effective_chat.id = 789
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        await handle_start(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "assistant Qonto" in call_kwargs["text"]
```

- [ ] **Step 7: Run full suite — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest -v`
Expected: ALL PASS

- [ ] **Step 8: Commit**

```bash
git add src/telegram/handlers.py src/config.py tests/test_onboarding.py tests/test_telegram_handlers.py
git commit -m "feat: /start routes by onboarding state (#41)"
```

---

## Task 3: Post-payment onboarding messages + token generation (#42)

**Files:**
- Create: `src/telegram/onboarding.py`
- Modify: `src/billing/webhooks.py`
- Test: `tests/test_onboarding.py`

- [ ] **Step 1: Write failing test for build_railway_messages**

```python
# tests/test_onboarding.py (append)
from src.telegram.onboarding import build_railway_messages
from src.models.proxy import ProxyConnection


@pytest.mark.asyncio
async def test_build_railway_messages_returns_instructions(db_session):
    from src.models.tenant import Tenant

    tenant = Tenant(name="Test")
    db_session.add(tenant)
    await db_session.flush()

    proxy = ProxyConnection(
        tenant_id=tenant.id,
        shared_token="tok_abc123",
        is_connected=False,
    )
    db_session.add(proxy)
    await db_session.commit()

    messages = await build_railway_messages(db_session, tenant.id)

    assert len(messages) == 2
    assert "railway" in messages[0].lower()
    assert "tok_abc123" in messages[0]
    assert "QONTO" in messages[1].upper()
```

- [ ] **Step 2: Run test — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_build_railway_messages_returns_instructions -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.telegram.onboarding'`

- [ ] **Step 3: Create src/telegram/onboarding.py**

```python
"""Onboarding message builders and reminder logic."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.proxy import ProxyConnection

logger = logging.getLogger(__name__)


async def build_railway_messages(session: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """Build the Railway deploy instruction messages for a tenant."""
    result = await session.execute(
        select(ProxyConnection).where(ProxyConnection.tenant_id == tenant_id)
    )
    proxy = result.scalar_one_or_none()
    if proxy is None:
        return ["Erreur : configuration proxy introuvable. Contacte le support."]

    ws_url = settings.webhook_base_url.replace("https://", "wss://").replace("http://", "ws://")
    template_url = (
        f"{settings.railway_template_url}"
        f"?envs=SHARED_TOKEN,CENTRAL_WS_URL"
        f"&SHARED_TOKEN={proxy.shared_token}"
        f"&CENTRAL_WS_URL={ws_url}/ws/{tenant_id}"
    )

    return [
        f"Deploie ton proxy Qonto en un clic :\n{template_url}",
        "Dans Railway, ajoute tes identifiants Qonto :\n"
        "- QONTO_ORGANIZATION_SLUG : ton slug d'organisation\n"
        "- QONTO_SECRET_KEY : ta cle API secrete\n\n"
        "Une fois deploye, je detecterai automatiquement la connexion.",
    ]


async def send_onboarding_messages(bot, session: AsyncSession, tenant_id: uuid.UUID, chat_id: int) -> None:
    """Send the post-payment onboarding messages to the user."""
    await bot.send_message(chat_id=chat_id, text="Paiement recu ! Ton abonnement est actif.")

    messages = await build_railway_messages(session, tenant_id)
    for msg in messages:
        await bot.send_message(chat_id=chat_id, text=msg)
```

- [ ] **Step 4: Run test — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_build_railway_messages_returns_instructions -v`
Expected: PASS

- [ ] **Step 5: Write failing test for webhook triggering onboarding**

```python
# tests/test_onboarding.py (append)
from src.billing.webhooks import handle_stripe_webhook
from src.models.subscription import Subscription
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

    # Tenant should be "paid"
    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "paid"

    # ProxyConnection should exist with a token
    from sqlalchemy import select

    result = await db_session.execute(
        select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id)
    )
    proxy = result.scalar_one_or_none()
    assert proxy is not None
    assert len(proxy.shared_token) > 20  # cryptographically secure token
```

- [ ] **Step 6: Run test — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_checkout_webhook_sets_paid_and_creates_proxy -v`
Expected: FAIL — tenant.onboarding_step not updated, no ProxyConnection created

- [ ] **Step 7: Modify webhooks.py to trigger onboarding**

In `src/billing/webhooks.py`, add imports and update `_handle_checkout_completed`:

```python
import secrets

from src.models.proxy import ProxyConnection


async def _handle_checkout_completed(checkout_session: dict, session: AsyncSession) -> None:
    """Create Subscription + ProxyConnection, set onboarding_step to paid."""
    metadata = checkout_session.get("metadata", {})
    telegram_user_id = int(metadata.get("telegram_user_id", 0))
    plan = metadata.get("plan", "solo")

    result = await session.execute(select(User).where(User.telegram_user_id == telegram_user_id))
    user = result.scalar_one_or_none()
    if user is None:
        return

    tenant_result = await session.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        return

    # Create or update subscription (existing logic)
    existing_result = await session.execute(
        select(Subscription).where(Subscription.tenant_id == tenant.id)
    )
    existing = existing_result.scalar_one_or_none()

    stripe_customer_id = checkout_session.get("customer", "") or ""
    stripe_subscription_id = checkout_session.get("subscription", "") or ""
    actions_limit = PLAN_LIMITS.get(plan, 50)

    if existing is not None:
        existing.stripe_customer_id = stripe_customer_id
        existing.stripe_subscription_id = stripe_subscription_id
        existing.plan = plan
        existing.status = "active"
        existing.actions_limit = actions_limit
    else:
        subscription = Subscription(
            tenant_id=tenant.id,
            stripe_customer_id=stripe_customer_id,
            stripe_subscription_id=stripe_subscription_id,
            plan=plan,
            status="active",
            actions_used=0,
            actions_limit=actions_limit,
        )
        session.add(subscription)

    # Create ProxyConnection with shared token (if not exists)
    proxy_result = await session.execute(
        select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id)
    )
    if proxy_result.scalar_one_or_none() is None:
        proxy = ProxyConnection(
            tenant_id=tenant.id,
            shared_token=secrets.token_urlsafe(32),
            is_connected=False,
        )
        session.add(proxy)

    # Advance onboarding
    tenant.onboarding_step = "paid"

    await session.commit()

    # Schedule 1h reminder (fire-and-forget)
    _schedule_onboarding_reminder(tenant.id)


def _schedule_onboarding_reminder(tenant_id) -> None:
    """Launch the 1h reminder as a background asyncio task."""
    import asyncio

    async def _run_reminder():
        from src.db import async_session_factory
        from src.telegram.onboarding import schedule_setup_reminder

        try:
            bot = None
            try:
                from src.main import bot_app

                if bot_app:
                    bot = bot_app.bot
            except Exception:
                pass
            if bot is None:
                return

            async with async_session_factory() as session:
                await schedule_setup_reminder(session, tenant_id, bot, delay_seconds=3600)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Onboarding reminder failed for tenant %s", tenant_id)

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_run_reminder())
    except RuntimeError:
        pass
```

- [ ] **Step 8: Run test — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_checkout_webhook_sets_paid_and_creates_proxy -v`
Expected: PASS

- [ ] **Step 9: Write failing test for send_onboarding_messages**

```python
# tests/test_onboarding.py (append)
from src.telegram.onboarding import send_onboarding_messages


@pytest.mark.asyncio
async def test_send_onboarding_messages_sends_three_messages():
    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    mock_session = AsyncMock()

    with patch(
        "src.telegram.onboarding.build_railway_messages",
        new=AsyncMock(return_value=["msg1", "msg2"]),
    ):
        await send_onboarding_messages(mock_bot, mock_session, uuid.uuid4(), chat_id=123)

    calls = mock_bot.send_message.call_args_list
    assert len(calls) == 3  # "Paiement recu" + 2 railway messages
    assert "Paiement" in calls[0].kwargs["text"]
```

- [ ] **Step 10: Run test — expect PASS** (already implemented in Step 3)

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py::test_send_onboarding_messages_sends_three_messages -v`
Expected: PASS

- [ ] **Step 11: Run full suite**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest -v`
Expected: ALL PASS

- [ ] **Step 12: Commit**

```bash
git add src/telegram/onboarding.py src/billing/webhooks.py tests/test_onboarding.py
git commit -m "feat: post-payment onboarding messages + token generation (#42)"
```

---

## Task 4: Detect proxy connection + "Connecte !" message (#43)

**Files:**
- Modify: `src/telegram/onboarding.py`
- Modify: `src/websocket/server.py`
- Test: `tests/test_onboarding.py`

- [ ] **Step 1: Write failing test for first proxy connection activation**

```python
# tests/test_onboarding.py (append)


@pytest.mark.asyncio
async def test_proxy_first_connection_activates_tenant(db_session):
    """When a proxy connects and tenant is 'paid', set to 'active'."""
    from src.telegram.onboarding import activate_tenant_on_proxy_connect

    tenant = Tenant(name="ProxyTest", onboarding_step="paid")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=77777, first_name="Proxy", tenant_id=tenant.id)
    db_session.add(user)
    proxy = ProxyConnection(tenant_id=tenant.id, shared_token="tok_proxy", is_connected=False)
    db_session.add(proxy)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await activate_tenant_on_proxy_connect(db_session, str(tenant.id), mock_bot)

    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "active"
    mock_bot.send_message.assert_called_once()
    assert "Connect" in mock_bot.send_message.call_args.kwargs["text"]


@pytest.mark.asyncio
async def test_proxy_connection_ignores_already_active(db_session):
    """When tenant is already 'active', don't send message."""
    from src.telegram.onboarding import activate_tenant_on_proxy_connect

    tenant = Tenant(name="Already", onboarding_step="active")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=88888, first_name="Active", tenant_id=tenant.id)
    db_session.add(user)
    proxy = ProxyConnection(tenant_id=tenant.id, shared_token="tok_active", is_connected=True)
    db_session.add(proxy)
    await db_session.commit()

    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock()

    await activate_tenant_on_proxy_connect(db_session, str(tenant.id), mock_bot)

    mock_bot.send_message.assert_not_called()
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "proxy"`
Expected: FAIL — `ImportError: cannot import name 'activate_tenant_on_proxy_connect'`

- [ ] **Step 3: Implement activate_tenant_on_proxy_connect in onboarding.py**

Append to `src/telegram/onboarding.py`:

```python
from src.models.tenant import Tenant, User


async def activate_tenant_on_proxy_connect(session: AsyncSession, tenant_id_str: str, bot) -> None:
    """Activate tenant and notify when proxy connects for the first time."""
    import uuid as _uuid

    tenant_uuid = _uuid.UUID(tenant_id_str)

    result = await session.execute(select(Tenant).where(Tenant.id == tenant_uuid))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.onboarding_step != "paid":
        return

    tenant.onboarding_step = "active"
    await session.commit()

    user_result = await session.execute(select(User).where(User.tenant_id == tenant_uuid))
    user = user_result.scalar_one_or_none()
    if user is None:
        return

    await bot.send_message(
        chat_id=user.telegram_user_id,
        text="Connecte ! Ton proxy Qonto est operationnel. Envoie-moi ton premier vocal.",
    )
```

- [ ] **Step 4: Run tests — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "proxy"`
Expected: PASS

- [ ] **Step 5: Fix token comparison in WebSocket server (timing attack prevention)**

In `src/websocket/server.py`, update the token validation in `websocket_endpoint` to use `secrets.compare_digest`:

```python
import secrets as _secrets

# ... in websocket_endpoint, replace:
#     if proxy_conn and proxy_conn.shared_token == token:
# with:
        if proxy_conn and token and _secrets.compare_digest(proxy_conn.shared_token, token):
```

- [ ] **Step 6: Wire activation into WebSocket server**

In `src/websocket/server.py`, after the `proxy_conn.is_connected = True` block, add:

```python
    # Activate tenant on first proxy connection
    try:
        from src.telegram.onboarding import activate_tenant_on_proxy_connect

        async for session in get_db():
            bot = None
            try:
                from src.main import bot_app

                if bot_app:
                    bot = bot_app.bot
            except Exception:
                pass
            if bot:
                await activate_tenant_on_proxy_connect(session, tenant_id, bot)
            break
    except Exception:
        logger.exception("Failed to activate tenant %s on proxy connect", tenant_id)
```

Add at the top of `server.py`:

```python
import logging

logger = logging.getLogger(__name__)
```

- [ ] **Step 7: Run full suite**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest -v`
Expected: ALL PASS

- [ ] **Step 8: Commit**

```bash
git add src/telegram/onboarding.py src/websocket/server.py tests/test_onboarding.py
git commit -m "feat: detect proxy connection + Connecte message (#43)"
```

---

## Task 5: 1h reminder for incomplete setup (#44)

**Files:**
- Modify: `src/telegram/onboarding.py`
- Test: `tests/test_onboarding.py`

Note: The reminder wiring in `webhooks.py` was already added in Task 3 Step 7 (`_schedule_onboarding_reminder`). This task implements the `schedule_setup_reminder` function it calls.

- [ ] **Step 1: Write failing test for reminder**

```python
# tests/test_onboarding.py (append)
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

    # Use delay=0 for testing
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
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "reminder"`
Expected: FAIL — `ImportError: cannot import name 'schedule_setup_reminder'`

- [ ] **Step 3: Implement schedule_setup_reminder in onboarding.py**

Append to `src/telegram/onboarding.py`:

```python
import asyncio


async def schedule_setup_reminder(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    bot,
    delay_seconds: int = 3600,
) -> None:
    """Wait, then send a one-shot reminder if tenant is still in 'paid' state.

    In production, callers must provide a fresh session (not one that was open before the delay).
    The _schedule_onboarding_reminder helper in webhooks.py creates a fresh session.
    The delay_seconds=0 path (tests) works with any session.
    """
    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)

    result = await session.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.onboarding_step != "paid":
        return

    user_result = await session.execute(select(User).where(User.tenant_id == tenant_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        return

    await bot.send_message(
        chat_id=user.telegram_user_id,
        text="Tu n'as pas encore connecte ton proxy Qonto. "
        "Tape /start pour revoir les instructions de deploiement Railway.",
    )
```

- [ ] **Step 4: Run tests — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "reminder"`
Expected: PASS

- [ ] **Step 5: Run full suite**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest -v`
Expected: ALL PASS

- [ ] **Step 6: Commit**

```bash
git add src/telegram/onboarding.py tests/test_onboarding.py
git commit -m "feat: 1h one-shot reminder for incomplete Railway setup (#44)"
```

---

## Task 6: Gate handlers for non-active tenants (#44)

**Files:**
- Modify: `src/telegram/handlers.py`
- Modify: `tests/test_telegram_handlers.py`
- Test: `tests/test_onboarding.py`

- [ ] **Step 1: Write failing test for handler gate**

```python
# tests/test_onboarding.py (append)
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
    ):
        await handle_message(update, context)

    mock_agent.assert_called_once()
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "handle_message"`
Expected: FAIL — agent runs for non-active user

- [ ] **Step 3: Add gate to handle_message and handle_voice**

In `src/telegram/handlers.py`, add `GATE_MESSAGES` dict and update both handlers:

```python
GATE_MESSAGES = {
    "new": "Tu n'as pas encore d'abonnement. Tape /start pour commencer.",
    "payment_pending": "Ton paiement est en attente. Tape /start pour obtenir le lien de paiement.",
    "paid": "Ton proxy Qonto n'est pas encore connecte. Tape /start pour revoir les instructions.",
}


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat:
        return

    text = update.message.text or ""
    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            update.effective_user.first_name or "inconnu",
        )

        if tenant.onboarding_step != "active":
            msg = GATE_MESSAGES.get(tenant.onboarding_step, GATE_MESSAGES["new"])
            await context.bot.send_message(chat_id=chat_id, text=msg)
            return

        response = await run_agent(session, tenant.id, text)

    await context.bot.send_message(chat_id=chat_id, text=response)


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat:
        return

    voice = update.message.voice or update.message.audio
    if not voice:
        return

    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            update.effective_user.first_name or "inconnu",
        )

        if tenant.onboarding_step != "active":
            msg = GATE_MESSAGES.get(tenant.onboarding_step, GATE_MESSAGES["new"])
            await context.bot.send_message(chat_id=chat_id, text=msg)
            return

        file = await context.bot.get_file(voice.file_id)
        audio_bytes = await file.download_as_bytearray()
        text = await transcribe_voice(bytes(audio_bytes))

        memo_summary = await process_voice_memo(session, tenant.id, text)
        if memo_summary:
            await context.bot.send_message(chat_id=chat_id, text=memo_summary)
            return

        response = await run_agent(session, tenant.id, text)

    await context.bot.send_message(chat_id=chat_id, text=response)
```

- [ ] **Step 4: Run onboarding gate tests — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest tests/test_onboarding.py -v -k "handle_message"`
Expected: PASS

- [ ] **Step 5: Fix existing handle_message tests in test_telegram_handlers.py**

The existing `test_handle_message_*` tests use `_make_fake_tenant()` which returns a MagicMock without `onboarding_step`. The gate will block them. Update `_make_fake_tenant` in `tests/test_telegram_handlers.py`:

```python
def _make_fake_tenant():
    tenant = MagicMock()
    tenant.id = FAKE_TENANT_ID
    tenant.onboarding_step = "active"
    return tenant
```

This was already done in Task 2 Step 6 for the `test_start_*` tests, but confirm it also covers `handle_message` tests. The same helper is used by both sets of tests.

- [ ] **Step 6: Run full suite — expect PASS**

Run: `cd /Users/YarmaVideos/Developer/agent-qonto && source .venv/bin/activate && pytest -v`
Expected: ALL PASS

- [ ] **Step 7: Commit**

```bash
git add src/telegram/handlers.py tests/test_onboarding.py tests/test_telegram_handlers.py
git commit -m "feat: gate handlers for non-active tenants (#44)"
```

---

## Dependency Execution Order

```
Task 1 (#41): onboarding_step on Tenant
  ↓
Task 2 (#41): /start routes by state + fix existing tests
  ↓
Task 3 (#42): post-payment messages + token generation + reminder wiring
  ↓
Parallel: Task 4 (#43) + Task 5 (#44) + Task 6 (#44)
```

Tasks 4, 5, and 6 are independent and can be executed in parallel after Task 3.
