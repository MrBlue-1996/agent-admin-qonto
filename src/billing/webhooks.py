import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.proxy import ProxyConnection
from src.models.subscription import Subscription
from src.models.tenant import Tenant, User
from src.security.tokens import generate_token, hash_token

PLAN_LIMITS = {
    "solo": 50,
    "pro": -1,  # unlimited
}


async def handle_stripe_webhook(payload: bytes, sig_header: str, session: AsyncSession) -> None:
    """Verify Stripe webhook signature and dispatch to event handlers."""
    event = stripe.Webhook.construct_event(payload, sig_header, settings.stripe_webhook_secret)

    # Stripe SDK v15+ StripeObject does not inherit from dict; .get() raises
    # AttributeError. Convert to a plain dict so downstream handlers can use
    # standard dict access.
    obj = _to_plain_dict(event.data.object)

    if event.type == "checkout.session.completed":
        await _handle_checkout_completed(obj, session)
    elif event.type == "customer.subscription.deleted":
        await _handle_subscription_deleted(obj, session)
    elif event.type == "customer.subscription.updated":
        await _handle_subscription_updated(obj, session)


def _to_plain_dict(obj):
    """Recursively convert a StripeObject (or nested object) to a plain dict."""
    if isinstance(obj, list):
        return [_to_plain_dict(item) for item in obj]
    if hasattr(obj, "to_dict"):
        return _to_plain_dict(obj.to_dict())
    if isinstance(obj, dict):
        return {k: _to_plain_dict(v) for k, v in obj.items()}
    return obj


async def _handle_checkout_completed(checkout_session: dict, session: AsyncSession) -> None:
    """Create a Subscription record after successful checkout."""
    metadata = checkout_session.get("metadata", {})
    telegram_user_id = int(metadata.get("telegram_user_id", 0))
    plan = metadata.get("plan", "solo")

    # Find user by telegram_user_id
    result = await session.execute(select(User).where(User.telegram_user_id == telegram_user_id))
    user = result.scalar_one_or_none()
    if user is None:
        return

    # Find tenant
    tenant_result = await session.execute(select(Tenant).where(Tenant.id == user.tenant_id))
    tenant = tenant_result.scalar_one_or_none()
    if tenant is None:
        return

    # Check if subscription already exists for this tenant
    existing_result = await session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    existing = existing_result.scalar_one_or_none()

    stripe_customer_id = checkout_session.get("customer", "") or ""
    stripe_subscription_id = checkout_session.get("subscription", "") or ""
    actions_limit = PLAN_LIMITS.get(plan, 50)

    if existing is not None:
        # Update existing subscription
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

    # Idempotent proxy creation: only generate a token on first checkout.
    # Webhook retries (Stripe replays the event for up to 3 days when a
    # delivery fails) must not rotate a token that is already in use by a
    # deployed proxy. Token rotation is the user's job via /start.
    proxy_result = await session.execute(select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id))
    existing_proxy = proxy_result.scalar_one_or_none()

    if existing_proxy is None:
        plaintext_token = generate_token()
        proxy = ProxyConnection(
            tenant_id=tenant.id,
            shared_token_hash=hash_token(plaintext_token),
            is_connected=False,
        )
        session.add(proxy)
    else:
        plaintext_token = None  # we only have the hash; webhook is a replay

    tenant.onboarding_step = "paid"

    await session.commit()

    if plaintext_token is not None:
        await _send_onboarding_messages_now(session, tenant.id, user.telegram_user_id, plaintext_token)
        _schedule_onboarding_reminder(tenant.id)


async def _send_onboarding_messages_now(
    session: AsyncSession, tenant_id, chat_id: int, plaintext_token: str
) -> None:
    """Send the Railway deploy link to the user immediately after payment.

    Errors are swallowed to avoid failing the Stripe webhook (DB state already committed).
    The 1h reminder remains as a safety net if this immediate send fails.
    """
    import logging

    try:
        from src.main import bot_app
        from src.telegram.onboarding import send_onboarding_messages

        if bot_app is None or bot_app.bot is None:
            return
        await send_onboarding_messages(bot_app.bot, session, tenant_id, chat_id, plaintext_token)
    except Exception:
        logging.getLogger(__name__).exception(
            "Failed to send immediate onboarding messages for tenant %s", tenant_id
        )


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


async def _handle_subscription_deleted(stripe_sub: dict, session: AsyncSession) -> None:
    """Mark subscription as canceled."""
    stripe_subscription_id = stripe_sub.get("id", "")

    result = await session.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
    )
    subscription = result.scalar_one_or_none()
    if subscription is not None:
        subscription.status = "canceled"
        await session.commit()


async def _handle_subscription_updated(stripe_sub: dict, session: AsyncSession) -> None:
    """Update plan and status on subscription update."""
    stripe_subscription_id = stripe_sub.get("id", "")
    new_status = stripe_sub.get("status", "active")

    result = await session.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
    )
    subscription = result.scalar_one_or_none()
    if subscription is None:
        return

    # Map Stripe statuses to our statuses
    status_map = {
        "active": "active",
        "paused": "paused",
        "canceled": "canceled",
        "past_due": "paused",
        "unpaid": "paused",
    }
    subscription.status = status_map.get(new_status, new_status)
    await session.commit()
