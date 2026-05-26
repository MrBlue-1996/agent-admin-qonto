import stripe
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.subscription import Subscription

stripe.api_key = settings.stripe_secret_key


async def _count_active_subscriptions(db: AsyncSession) -> int:
    """Count subscriptions that are not canceled (active or paused)."""
    result = await db.execute(select(func.count(Subscription.id)).where(Subscription.status != "canceled"))
    return result.scalar() or 0


async def create_checkout_session(telegram_user_id: int, plan: str = "solo", db: AsyncSession | None = None) -> str:
    """Create a Stripe Checkout session and return the session URL."""
    params = dict(
        payment_method_types=["card"],
        line_items=[
            {
                "price_data": {
                    "currency": "eur",
                    "product_data": {
                        "name": f"Agent Qonto — plan {plan.capitalize()}",
                    },
                    "unit_amount": 990,
                    "recurring": {"interval": "month"},
                },
                "quantity": 1,
            }
        ],
        mode="subscription",
        metadata={
            "telegram_user_id": str(telegram_user_id),
            "plan": plan,
        },
        success_url=f"{settings.webhook_base_url}/billing/success",
        cancel_url=f"{settings.webhook_base_url}/billing/cancel",
    )

    # Early bird promo: Solo only, coupon configured, quota not reached
    if (
        plan == "solo"
        and settings.stripe_early_bird_coupon
        and db is not None
        and await _count_active_subscriptions(db) < settings.early_bird_max
    ):
        params["discounts"] = [{"coupon": settings.stripe_early_bird_coupon}]

    session = stripe.checkout.Session.create(**params)
    return session.url
