"""Tests for Stripe billing: checkout, webhooks, and usage tracking."""

import uuid
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.billing.stripe_checkout import create_checkout_session
from src.billing.usage import check_can_act, get_usage, increment_usage
from src.billing.webhooks import handle_stripe_webhook
from src.models.subscription import Subscription
from src.models.tenant import Tenant, User

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _create_tenant_and_user(session: AsyncSession, telegram_user_id: int = 123456):
    """Create and persist a Tenant + User, returning (tenant, user)."""
    tenant = Tenant(name="Test Tenant")
    session.add(tenant)
    await session.flush()

    user = User(
        telegram_user_id=telegram_user_id,
        first_name="Alice",
        tenant_id=tenant.id,
    )
    session.add(user)
    await session.commit()
    return tenant, user


async def _create_subscription(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    plan: str = "solo",
    actions_used: int = 0,
    actions_limit: int = 50,
    stripe_subscription_id: str = "sub_test123",
):
    sub = Subscription(
        tenant_id=tenant_id,
        stripe_customer_id="cus_test123",
        stripe_subscription_id=stripe_subscription_id,
        plan=plan,
        status="active",
        actions_used=actions_used,
        actions_limit=actions_limit,
    )
    session.add(sub)
    await session.commit()
    return sub


# ---------------------------------------------------------------------------
# create_checkout_session
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_checkout_session_returns_url():
    """create_checkout_session should return the Stripe session URL and key on tenant_id."""
    mock_session = MagicMock()
    mock_session.url = "https://checkout.stripe.com/pay/cs_test_abc123"
    tenant_id = uuid.uuid4()

    with patch("src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_session) as mock_create:
        url = await create_checkout_session(tenant_id=tenant_id, plan="solo")

    assert url == "https://checkout.stripe.com/pay/cs_test_abc123"
    mock_create.assert_called_once()
    call_kwargs = mock_create.call_args.kwargs
    assert call_kwargs["metadata"]["tenant_id"] == str(tenant_id)
    assert "telegram_user_id" not in call_kwargs["metadata"]
    assert call_kwargs["metadata"]["plan"] == "solo"
    assert call_kwargs["subscription_data"]["metadata"]["tenant_id"] == str(tenant_id)
    assert call_kwargs["subscription_data"]["metadata"]["plan"] == "solo"
    assert call_kwargs["mode"] == "subscription"


@pytest.mark.asyncio
async def test_create_checkout_session_pro_plan():
    """create_checkout_session passes plan=pro in metadata."""
    mock_session = MagicMock()
    mock_session.url = "https://checkout.stripe.com/pay/cs_pro"

    with patch("src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_session) as mock_create:
        url = await create_checkout_session(tenant_id=uuid.uuid4(), plan="pro")

    assert url == "https://checkout.stripe.com/pay/cs_pro"
    call_kwargs = mock_create.call_args.kwargs
    assert call_kwargs["metadata"]["plan"] == "pro"


@pytest.mark.asyncio
async def test_create_checkout_session_custom_success_url():
    """Web signup overrides success_url to send the user straight to Qonto connect."""
    mock_session = MagicMock()
    mock_session.url = "https://checkout.stripe.com/pay/cs_su"
    connect_url = "https://bot.example/oauth/qonto/start?tk=abc"

    with patch("src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_session) as mock_create:
        await create_checkout_session(tenant_id=uuid.uuid4(), plan="solo", success_url=connect_url)

    assert mock_create.call_args.kwargs["success_url"] == connect_url


# ---------------------------------------------------------------------------
# Early bird coupon
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_checkout_with_early_bird_coupon(db_session: AsyncSession):
    """Solo checkout applies coupon when < early_bird_max subscriptions exist."""
    mock_stripe_session = MagicMock()
    mock_stripe_session.url = "https://checkout.stripe.com/pay/cs_promo"

    with (
        patch("src.billing.stripe_checkout.settings") as mock_settings,
        patch(
            "src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_stripe_session
        ) as mock_create,
    ):
        mock_settings.stripe_early_bird_coupon = "EARLY_BIRD_3EUR"
        mock_settings.early_bird_max = 10
        mock_settings.webhook_base_url = "https://test.example.com"

        url = await create_checkout_session(tenant_id=uuid.uuid4(), plan="solo", db=db_session)

    assert url == "https://checkout.stripe.com/pay/cs_promo"
    call_kwargs = mock_create.call_args.kwargs
    assert call_kwargs["discounts"] == [{"coupon": "EARLY_BIRD_3EUR"}]


@pytest.mark.asyncio
async def test_checkout_no_coupon_when_quota_reached(db_session: AsyncSession):
    """Solo checkout does NOT apply coupon when >= early_bird_max subscriptions exist."""
    # Create 10 active subscriptions to fill the quota
    for i in range(10):
        tenant = Tenant(name=f"Tenant {i}")
        db_session.add(tenant)
        await db_session.flush()
        sub = Subscription(
            tenant_id=tenant.id,
            stripe_customer_id=f"cus_{i}",
            stripe_subscription_id=f"sub_{i}",
            plan="solo",
            status="active",
            actions_used=0,
            actions_limit=50,
        )
        db_session.add(sub)
    await db_session.commit()

    mock_stripe_session = MagicMock()
    mock_stripe_session.url = "https://checkout.stripe.com/pay/cs_no_promo"

    with (
        patch("src.billing.stripe_checkout.settings") as mock_settings,
        patch(
            "src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_stripe_session
        ) as mock_create,
    ):
        mock_settings.stripe_early_bird_coupon = "EARLY_BIRD_3EUR"
        mock_settings.early_bird_max = 10
        mock_settings.webhook_base_url = "https://test.example.com"

        url = await create_checkout_session(tenant_id=uuid.uuid4(), plan="solo", db=db_session)

    assert url == "https://checkout.stripe.com/pay/cs_no_promo"
    call_kwargs = mock_create.call_args.kwargs
    assert "discounts" not in call_kwargs


@pytest.mark.asyncio
async def test_checkout_no_coupon_for_pro_plan(db_session: AsyncSession):
    """Pro checkout never applies early bird coupon."""
    mock_stripe_session = MagicMock()
    mock_stripe_session.url = "https://checkout.stripe.com/pay/cs_pro"

    with (
        patch("src.billing.stripe_checkout.settings") as mock_settings,
        patch(
            "src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_stripe_session
        ) as mock_create,
    ):
        mock_settings.stripe_early_bird_coupon = "EARLY_BIRD_3EUR"
        mock_settings.early_bird_max = 10
        mock_settings.webhook_base_url = "https://test.example.com"

        url = await create_checkout_session(tenant_id=uuid.uuid4(), plan="pro", db=db_session)

    assert url == "https://checkout.stripe.com/pay/cs_pro"
    call_kwargs = mock_create.call_args.kwargs
    assert "discounts" not in call_kwargs


@pytest.mark.asyncio
async def test_checkout_no_coupon_when_not_configured():
    """No coupon applied when STRIPE_EARLY_BIRD_COUPON is empty."""
    mock_stripe_session = MagicMock()
    mock_stripe_session.url = "https://checkout.stripe.com/pay/cs_no_config"

    with (
        patch("src.billing.stripe_checkout.settings") as mock_settings,
        patch(
            "src.billing.stripe_checkout.stripe.checkout.Session.create", return_value=mock_stripe_session
        ) as mock_create,
    ):
        mock_settings.stripe_early_bird_coupon = ""
        mock_settings.early_bird_max = 10
        mock_settings.webhook_base_url = "https://test.example.com"

        url = await create_checkout_session(tenant_id=uuid.uuid4(), plan="solo", db=None)

    assert url == "https://checkout.stripe.com/pay/cs_no_config"
    call_kwargs = mock_create.call_args.kwargs
    assert "discounts" not in call_kwargs


# ---------------------------------------------------------------------------
# handle_stripe_webhook — checkout.session.completed
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_checkout_completed_creates_subscription(db_session: AsyncSession):
    """checkout.session.completed (keyed on tenant_id) creates a Subscription, marks paid, no proxy."""
    tenant, _user = await _create_tenant_and_user(db_session, telegram_user_id=111)

    fake_event = MagicMock()
    fake_event.type = "checkout.session.completed"
    fake_event.data.object = {
        "metadata": {"tenant_id": str(tenant.id), "plan": "solo"},
        "customer": "cus_abc",
        "subscription": "sub_abc",
    }

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub is not None
    assert sub.plan == "solo"
    assert sub.status == "active"
    assert sub.stripe_customer_id == "cus_abc"
    assert sub.stripe_subscription_id == "sub_abc"
    assert sub.actions_limit == 50

    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "paid"

    # Web-first: payment no longer provisions a Railway proxy token.
    from src.models.proxy import ProxyConnection

    proxy = (
        await db_session.execute(select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id))
    ).scalar_one_or_none()
    assert proxy is None


@pytest.mark.asyncio
async def test_webhook_checkout_completed_pro_plan(db_session: AsyncSession):
    """checkout.session.completed with plan=pro sets actions_limit=-1."""
    tenant, _user = await _create_tenant_and_user(db_session, telegram_user_id=222)

    fake_event = MagicMock()
    fake_event.type = "checkout.session.completed"
    fake_event.data.object = {
        "metadata": {"tenant_id": str(tenant.id), "plan": "pro"},
        "customer": "cus_pro",
        "subscription": "sub_pro",
    }

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub is not None
    assert sub.plan == "pro"
    assert sub.actions_limit == -1


# ---------------------------------------------------------------------------
# handle_stripe_webhook — customer.subscription.deleted
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_subscription_deleted_cancels(db_session: AsyncSession):
    """customer.subscription.deleted should set status='canceled'."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=333)
    await _create_subscription(db_session, tenant.id, stripe_subscription_id="sub_del")

    fake_event = MagicMock()
    fake_event.type = "customer.subscription.deleted"
    fake_event.data.object = {"id": "sub_del"}

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub.status == "canceled"


# ---------------------------------------------------------------------------
# handle_stripe_webhook — customer.subscription.updated
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_subscription_updated_status(db_session: AsyncSession):
    """customer.subscription.updated should update the subscription status."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=444)
    await _create_subscription(db_session, tenant.id, stripe_subscription_id="sub_upd")

    fake_event = MagicMock()
    fake_event.type = "customer.subscription.updated"
    fake_event.data.object = {"id": "sub_upd", "status": "past_due"}

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub.status == "paused"


# ---------------------------------------------------------------------------
# handle_stripe_webhook — invoice payment lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_webhook_invoice_payment_succeeded_resets_usage(db_session: AsyncSession):
    """invoice.payment_succeeded should reset usage and reactivate the subscription."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=445)
    await _create_subscription(
        db_session,
        tenant.id,
        actions_used=37,
        stripe_subscription_id="sub_invoice_ok",
    )

    fake_event = MagicMock()
    fake_event.type = "invoice.payment_succeeded"
    fake_event.data.object = {"subscription": "sub_invoice_ok"}

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub.actions_used == 0
    assert sub.status == "active"


@pytest.mark.asyncio
async def test_webhook_invoice_payment_failed_pauses_subscription(db_session: AsyncSession):
    """invoice.payment_failed should pause the subscription."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=446)
    await _create_subscription(db_session, tenant.id, stripe_subscription_id="sub_invoice_failed")

    fake_event = MagicMock()
    fake_event.type = "invoice.payment_failed"
    fake_event.data.object = {"subscription": "sub_invoice_failed"}

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub.status == "paused"


@pytest.mark.asyncio
async def test_webhook_subscription_created_fallback_creates_subscription(db_session: AsyncSession):
    """customer.subscription.created should create the row if checkout was missed."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=447)

    fake_event = MagicMock()
    fake_event.type = "customer.subscription.created"
    fake_event.data.object = {
        "id": "sub_created",
        "customer": "cus_created",
        "status": "active",
        "metadata": {"tenant_id": str(tenant.id), "plan": "pro"},
    }

    with patch("src.billing.webhooks.stripe.Webhook.construct_event", return_value=fake_event):
        await handle_stripe_webhook(b"payload", "sig_header", db_session)

    from sqlalchemy import select

    result = await db_session.execute(select(Subscription).where(Subscription.tenant_id == tenant.id))
    sub = result.scalar_one_or_none()
    assert sub is not None
    assert sub.stripe_customer_id == "cus_created"
    assert sub.stripe_subscription_id == "sub_created"
    assert sub.plan == "pro"
    assert sub.status == "active"
    assert sub.actions_limit == -1

    await db_session.refresh(tenant)
    assert tenant.onboarding_step == "paid"


# ---------------------------------------------------------------------------
# increment_usage
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_increment_usage_increments(db_session: AsyncSession):
    """increment_usage should increment actions_used by 1."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=555)
    await _create_subscription(db_session, tenant.id, actions_used=5, actions_limit=50)

    used, limit = await increment_usage(db_session, tenant.id)

    assert used == 6
    assert limit == 50


@pytest.mark.asyncio
async def test_increment_usage_no_subscription(db_session: AsyncSession):
    """increment_usage returns (0, 0) when no subscription exists."""
    random_tenant_id = uuid.uuid4()
    used, limit = await increment_usage(db_session, random_tenant_id)
    assert used == 0
    assert limit == 0


# ---------------------------------------------------------------------------
# check_can_act
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_can_act_under_limit(db_session: AsyncSession):
    """check_can_act returns True when actions_used < actions_limit."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=666)
    await _create_subscription(db_session, tenant.id, actions_used=10, actions_limit=50)

    can_act = await check_can_act(db_session, tenant.id)
    assert can_act is True


@pytest.mark.asyncio
async def test_check_can_act_at_limit(db_session: AsyncSession):
    """check_can_act returns False when actions_used >= actions_limit."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=777)
    await _create_subscription(db_session, tenant.id, actions_used=50, actions_limit=50)

    can_act = await check_can_act(db_session, tenant.id)
    assert can_act is False


@pytest.mark.asyncio
async def test_check_can_act_pro_plan_unlimited(db_session: AsyncSession):
    """check_can_act returns True for pro plan (actions_limit=-1) regardless of usage."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=888)
    await _create_subscription(db_session, tenant.id, plan="pro", actions_used=999, actions_limit=-1)

    can_act = await check_can_act(db_session, tenant.id)
    assert can_act is True


@pytest.mark.asyncio
async def test_check_can_act_no_subscription(db_session: AsyncSession):
    """check_can_act returns False when no subscription exists."""
    random_tenant_id = uuid.uuid4()
    can_act = await check_can_act(db_session, random_tenant_id)
    assert can_act is False


# ---------------------------------------------------------------------------
# get_usage
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_usage_returns_correct_data(db_session: AsyncSession):
    """get_usage returns the correct usage dict."""
    tenant, _ = await _create_tenant_and_user(db_session, telegram_user_id=999)
    await _create_subscription(db_session, tenant.id, plan="solo", actions_used=12, actions_limit=50)

    usage = await get_usage(db_session, tenant.id)

    assert usage == {"actions_used": 12, "actions_limit": 50, "plan": "solo"}


@pytest.mark.asyncio
async def test_get_usage_no_subscription(db_session: AsyncSession):
    """get_usage returns zero-values when no subscription exists."""
    random_tenant_id = uuid.uuid4()
    usage = await get_usage(db_session, random_tenant_id)
    assert usage == {"actions_used": 0, "actions_limit": 0, "plan": "none"}
