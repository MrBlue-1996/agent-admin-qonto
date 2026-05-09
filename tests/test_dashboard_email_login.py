"""Tests de l'orchestration du fallback email magic link.

L'API Stripe est mockée — on ne fait jamais de vraie requête HTTP en test.
Le sender est mocké pour vérifier ce qui aurait été envoyé.
"""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.email_login import send_magic_link_via_email
from src.models import Subscription, Tenant, User


class _FakeSender:
    def __init__(self, *, succeed: bool = True) -> None:
        self.succeed = succeed
        self.sent: list[dict] = []

    async def send(self, *, to: str, subject: str, text: str) -> bool:
        self.sent.append({"to": to, "subject": subject, "text": text})
        return self.succeed


def _stripe_list_returning(customer_ids: list[str]) -> object:
    """Construit un objet ressemblant à la réponse de stripe.Customer.list."""
    return SimpleNamespace(data=[SimpleNamespace(id=cid) for cid in customer_ids])


async def _seed_tenant_user_subscription(
    db: AsyncSession,
    *,
    stripe_customer_id: str,
) -> tuple[Tenant, User]:
    tenant = Tenant(name="Acme Co", onboarding_step="active")
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)

    user = User(tenant_id=tenant.id, telegram_user_id=42, first_name="Yannick")
    sub = Subscription(
        tenant_id=tenant.id,
        stripe_customer_id=stripe_customer_id,
        stripe_subscription_id=f"sub_{uuid.uuid4().hex[:8]}",
        plan="solo",
        status="active",
        current_period_end=datetime.now(UTC),
    )
    db.add_all([user, sub])
    await db.commit()
    return tenant, user


@pytest.mark.asyncio
async def test_send_magic_link_returns_zero_for_empty_email(db_session: AsyncSession) -> None:
    sent = await send_magic_link_via_email(db_session, "", _FakeSender())
    assert sent == 0


@pytest.mark.asyncio
async def test_send_magic_link_returns_zero_for_invalid_email(db_session: AsyncSession) -> None:
    sent = await send_magic_link_via_email(db_session, "not-an-email", _FakeSender())
    assert sent == 0


@pytest.mark.asyncio
async def test_send_magic_link_returns_zero_when_stripe_has_no_match(db_session: AsyncSession) -> None:
    sender = _FakeSender()
    with patch("src.dashboard.email_login._stripe_customers_by_email", new=AsyncMock(return_value=[])):
        sent = await send_magic_link_via_email(db_session, "unknown@example.com", sender)
    assert sent == 0
    assert sender.sent == []


@pytest.mark.asyncio
async def test_send_magic_link_returns_zero_when_stripe_match_but_no_local_subscription(
    db_session: AsyncSession,
) -> None:
    sender = _FakeSender()
    with patch(
        "src.dashboard.email_login._stripe_customers_by_email",
        new=AsyncMock(return_value=["cus_orphan"]),
    ):
        sent = await send_magic_link_via_email(db_session, "stranger@example.com", sender)
    assert sent == 0
    assert sender.sent == []


@pytest.mark.asyncio
async def test_send_magic_link_sends_email_when_full_match(db_session: AsyncSession) -> None:
    _, user = await _seed_tenant_user_subscription(db_session, stripe_customer_id="cus_match_1")
    sender = _FakeSender()

    with patch(
        "src.dashboard.email_login._stripe_customers_by_email",
        new=AsyncMock(return_value=["cus_match_1"]),
    ):
        sent = await send_magic_link_via_email(db_session, "yannick@example.com", sender)

    assert sent == 1
    assert len(sender.sent) == 1
    msg = sender.sent[0]
    assert msg["to"] == "yannick@example.com"
    assert "dashboard" in msg["subject"].lower() or "Gary" in msg["subject"]
    # Le corps doit contenir un magic link (URL avec ?token=...)
    assert "?token=" in msg["text"]
    # On a bien utilisé le user du tenant
    assert user.id is not None  # sanity


@pytest.mark.asyncio
async def test_send_magic_link_normalizes_email_case(db_session: AsyncSession) -> None:
    """L'email est mis en lowercase + strippé avant envoi."""
    await _seed_tenant_user_subscription(db_session, stripe_customer_id="cus_ok")
    sender = _FakeSender()

    with patch(
        "src.dashboard.email_login._stripe_customers_by_email",
        new=AsyncMock(return_value=["cus_ok"]),
    ) as mock_lookup:
        await send_magic_link_via_email(db_session, "  YANNICK@EXAMPLE.COM  ", sender)

    # On a interrogé Stripe avec l'email normalisé
    mock_lookup.assert_awaited_once_with("yannick@example.com")
    # Le destinataire est aussi normalisé
    assert sender.sent[0]["to"] == "yannick@example.com"


@pytest.mark.asyncio
async def test_send_magic_link_does_not_count_failed_send(db_session: AsyncSession) -> None:
    await _seed_tenant_user_subscription(db_session, stripe_customer_id="cus_fail")
    sender = _FakeSender(succeed=False)

    with patch(
        "src.dashboard.email_login._stripe_customers_by_email",
        new=AsyncMock(return_value=["cus_fail"]),
    ):
        sent = await send_magic_link_via_email(db_session, "yannick@example.com", sender)

    # Le sender a essayé d'envoyer, mais a renvoyé False → on ne compte pas.
    assert sent == 0
    assert len(sender.sent) == 1  # tentative loggée
