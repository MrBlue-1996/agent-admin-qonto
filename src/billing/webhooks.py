import logging
import uuid

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.subscription import Subscription
from src.models.tenant import Tenant, User
from src.telegram.onboarding import send_connect_qonto_message

logger = logging.getLogger(__name__)

PLAN_LIMITS = {
    "solo": 50,
    "pro": -1,  # unlimited
}

STATUS_MAP = {
    "active": "active",
    "paused": "paused",
    "canceled": "canceled",
    "past_due": "paused",
    "unpaid": "paused",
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
    elif event.type == "customer.subscription.created":
        await _handle_subscription_created(obj, session)
    elif event.type == "customer.subscription.deleted":
        await _handle_subscription_deleted(obj, session)
    elif event.type == "customer.subscription.updated":
        await _handle_subscription_updated(obj, session)
    elif event.type == "invoice.payment_succeeded":
        await _handle_invoice_payment_succeeded(obj, session)
    elif event.type == "invoice.payment_failed":
        await _handle_invoice_payment_failed(obj, session)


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
    """Create/refresh the Subscription after checkout and mark the tenant paid.

    Web-first : le compte est retrouvé par `tenant_id` (metadata). Plus de token
    proxy ; on pousse vers la connexion Qonto (message Telegram si un chat est déjà
    relié, sinon le navigateur enchaîne via le success_url du Checkout).
    """
    metadata = checkout_session.get("metadata", {})
    tenant_id_raw = metadata.get("tenant_id")
    plan = metadata.get("plan", "solo")
    if not tenant_id_raw:
        return
    try:
        tenant_id = uuid.UUID(tenant_id_raw)
    except (ValueError, TypeError):
        return

    tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tenant is None:
        return

    existing = (
        await session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    ).scalar_one_or_none()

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
        session.add(
            Subscription(
                tenant_id=tenant.id,
                stripe_customer_id=stripe_customer_id,
                stripe_subscription_id=stripe_subscription_id,
                plan=plan,
                status="active",
                actions_used=0,
                actions_limit=actions_limit,
            )
        )

    # Ne pas rétrograder un tenant déjà connecté : l'ordre Stripe ↔ navigateur
    # n'est pas garanti, le callback OAuth a pu passer "active" avant ce webhook.
    if tenant.onboarding_step != "active":
        tenant.onboarding_step = "paid"

    await session.commit()

    await _notify_connect_qonto_if_linked(session, tenant.id)


async def _notify_connect_qonto_if_linked(session: AsyncSession, tenant_id) -> None:
    """Pousse « Se connecter avec Qonto » sur Telegram si un chat est déjà relié.

    Les inscrits web n'ont pas encore de Telegram à ce stade : le navigateur prend
    le relais (success_url). Les erreurs sont avalées pour ne pas faire échouer le
    webhook (l'état DB est déjà committé).
    """
    user = (
        (await session.execute(select(User).where(User.tenant_id == tenant_id, User.telegram_user_id.is_not(None))))
        .scalars()
        .first()
    )
    if user is None or user.telegram_user_id is None:
        return
    try:
        from src.main import bot_app

        if bot_app is None or bot_app.bot is None:
            return
        await send_connect_qonto_message(bot_app.bot, session, tenant_id, user.telegram_user_id)
    except Exception:
        logger.exception("connect-Qonto message failed for tenant %s", tenant_id)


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


async def _handle_subscription_created(stripe_sub: dict, session: AsyncSession) -> None:
    """Create a local subscription if the checkout webhook did not arrive."""
    stripe_subscription_id = stripe_sub.get("id", "") or ""
    if not stripe_subscription_id:
        return

    existing = (
        await session.execute(
            select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return

    metadata = stripe_sub.get("metadata", {}) or {}
    tenant_id_raw = metadata.get("tenant_id")
    plan = metadata.get("plan", "solo")
    if not tenant_id_raw:
        return
    try:
        tenant_id = uuid.UUID(tenant_id_raw)
    except (ValueError, TypeError):
        return

    tenant = (await session.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tenant is None:
        return

    status = STATUS_MAP.get(stripe_sub.get("status", "active"), stripe_sub.get("status", "active"))
    actions_limit = PLAN_LIMITS.get(plan, 50)
    stripe_customer_id = stripe_sub.get("customer", "") or ""

    tenant_subscription = (
        await session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    ).scalar_one_or_none()
    if tenant_subscription is not None:
        tenant_subscription.stripe_customer_id = stripe_customer_id
        tenant_subscription.stripe_subscription_id = stripe_subscription_id
        tenant_subscription.plan = plan
        tenant_subscription.status = status
        tenant_subscription.actions_limit = actions_limit
    else:
        session.add(
            Subscription(
                tenant_id=tenant.id,
                stripe_customer_id=stripe_customer_id,
                stripe_subscription_id=stripe_subscription_id,
                plan=plan,
                status=status,
                actions_used=0,
                actions_limit=actions_limit,
            )
        )

    if tenant.onboarding_step != "active":
        tenant.onboarding_step = "paid"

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

    subscription.status = STATUS_MAP.get(new_status, new_status)
    await session.commit()


async def _handle_invoice_payment_succeeded(invoice: dict, session: AsyncSession) -> None:
    """Reset monthly usage when Stripe confirms a renewal payment."""
    stripe_subscription_id = invoice.get("subscription", "") or ""
    if not stripe_subscription_id:
        return

    result = await session.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
    )
    subscription = result.scalar_one_or_none()
    if subscription is None:
        return

    subscription.actions_used = 0
    subscription.status = "active"
    await session.commit()


async def _handle_invoice_payment_failed(invoice: dict, session: AsyncSession) -> None:
    """Pause usage when Stripe cannot collect the subscription renewal."""
    stripe_subscription_id = invoice.get("subscription", "") or ""
    if not stripe_subscription_id:
        return

    result = await session.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == stripe_subscription_id)
    )
    subscription = result.scalar_one_or_none()
    if subscription is None:
        return

    subscription.status = "paused"
    await session.commit()
