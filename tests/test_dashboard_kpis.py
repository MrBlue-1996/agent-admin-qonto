"""Tests des calculs KPI du dashboard."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.kpis import calc_ca_ytd_cents, cents_to_eur
from src.models import InvoiceSnapshot, Tenant


async def _seed_tenant(db: AsyncSession) -> uuid.UUID:
    tenant = Tenant(name="Acme Co", onboarding_step="active")
    db.add(tenant)
    await db.commit()
    return tenant.id


def _invoice(
    tenant_id: uuid.UUID,
    *,
    status: str,
    issue: date,
    ht_cents: int,
    ttc_cents: int | None = None,
) -> InvoiceSnapshot:
    return InvoiceSnapshot(
        tenant_id=tenant_id,
        qonto_id=str(uuid.uuid4()),
        qonto_number="F-001",
        client_qonto_id=None,
        issue_date=issue,
        amount_ht_cents=ht_cents,
        amount_ttc_cents=ttc_cents if ttc_cents is not None else ht_cents,
        status=status,
        synced_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_ca_ytd_sums_unpaid_and_paid_in_current_year(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 15), ht_cents=10_000),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), ht_cents=20_000),
            _invoice(tenant_id, status="draft", issue=date(2026, 3, 1), ht_cents=999_999),
            _invoice(tenant_id, status="canceled", issue=date(2026, 2, 1), ht_cents=999_999),
        ]
    )
    await db_session.commit()

    total = await calc_ca_ytd_cents(db_session, tenant_id, today=today)
    assert total == 30_000


@pytest.mark.asyncio
async def test_ca_ytd_excludes_previous_year(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2025, 12, 31), ht_cents=999_999),
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 1), ht_cents=5_000),
        ]
    )
    await db_session.commit()

    total = await calc_ca_ytd_cents(db_session, tenant_id, today=today)
    assert total == 5_000


@pytest.mark.asyncio
async def test_ca_ytd_excludes_future_dates(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="unpaid", issue=date(2026, 5, 1), ht_cents=10_000),
            _invoice(tenant_id, status="unpaid", issue=today + timedelta(days=30), ht_cents=999_999),
        ]
    )
    await db_session.commit()

    total = await calc_ca_ytd_cents(db_session, tenant_id, today=today)
    assert total == 10_000


@pytest.mark.asyncio
async def test_ca_ytd_isolated_per_tenant(db_session: AsyncSession) -> None:
    tenant_a = await _seed_tenant(db_session)

    other = Tenant(name="Other Co", onboarding_step="active")
    db_session.add(other)
    await db_session.commit()
    tenant_b = other.id

    today = date(2026, 5, 8)
    db_session.add_all(
        [
            _invoice(tenant_a, status="paid", issue=date(2026, 1, 15), ht_cents=1_000),
            _invoice(tenant_b, status="paid", issue=date(2026, 1, 15), ht_cents=999_999),
        ]
    )
    await db_session.commit()

    assert await calc_ca_ytd_cents(db_session, tenant_a, today=today) == 1_000
    assert await calc_ca_ytd_cents(db_session, tenant_b, today=today) == 999_999


@pytest.mark.asyncio
async def test_ca_ytd_returns_zero_when_no_invoices(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    total = await calc_ca_ytd_cents(db_session, tenant_id, today=date(2026, 5, 8))
    assert total == 0


def test_cents_to_eur_formats_with_thin_spaces() -> None:
    assert cents_to_eur(0) == "0 €"
    assert cents_to_eur(99) == "0 €"
    assert cents_to_eur(100) == "1 €"
    assert cents_to_eur(123_456_00) == "123 456 €"
    assert cents_to_eur(1_234_567_00) == "1 234 567 €"
