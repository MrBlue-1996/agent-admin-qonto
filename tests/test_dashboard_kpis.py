"""Tests des calculs KPI du dashboard."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.kpis import (
    annual_objective_cents,
    calc_ca_ytd_cents,
    calc_monthly_ca_cents,
    cents_to_eur,
    monthly_objective_cents,
)
from src.dashboard.routes import _eur_str_to_cents
from src.models import DashboardSettings, InvoiceSnapshot, Tenant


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


@pytest.mark.asyncio
async def test_monthly_ca_returns_12_values(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 15), ht_cents=1_000),
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 28), ht_cents=2_000),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 5, 1), ht_cents=4_000),
            _invoice(tenant_id, status="draft", issue=date(2026, 7, 1), ht_cents=999),
        ]
    )
    await db_session.commit()

    monthly = await calc_monthly_ca_cents(db_session, tenant_id, year=2026)
    assert len(monthly) == 12
    assert monthly[0] == 3_000  # janvier
    assert monthly[4] == 4_000  # mai
    assert monthly[6] == 0  # juillet, brouillon ignoré
    assert sum(monthly) == 7_000


@pytest.mark.asyncio
async def test_monthly_ca_isolates_year(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2025, 5, 1), ht_cents=999),
            _invoice(tenant_id, status="paid", issue=date(2026, 5, 1), ht_cents=1_000),
        ]
    )
    await db_session.commit()

    monthly_2026 = await calc_monthly_ca_cents(db_session, tenant_id, year=2026)
    monthly_2025 = await calc_monthly_ca_cents(db_session, tenant_id, year=2025)
    assert monthly_2026[4] == 1_000
    assert monthly_2025[4] == 999


def _settings(mode: str, annual: int | None = None, monthly: dict | None = None) -> DashboardSettings:
    return DashboardSettings(
        tenant_id=uuid.uuid4(),
        objective_mode=mode,
        objective_annual_cents=annual,
        objective_monthly_cents=monthly,
    )


def test_monthly_objective_annual_mode_divides_by_12() -> None:
    s = _settings("annual", annual=120_000_00)  # 120k €
    monthly = monthly_objective_cents(s)
    assert monthly == [10_000_00] * 12
    assert annual_objective_cents(s) == 120_000_00


def test_monthly_objective_monthly_mode_uses_dict() -> None:
    s = _settings("monthly", monthly={"1": 5_000_00, "2": 10_000_00, "12": 15_000_00})
    monthly = monthly_objective_cents(s)
    assert monthly[0] == 5_000_00
    assert monthly[1] == 10_000_00
    assert monthly[11] == 15_000_00
    assert monthly[5] == 0  # mois non saisi
    assert annual_objective_cents(s) == 30_000_00


def test_monthly_objective_returns_none_when_undefined() -> None:
    assert monthly_objective_cents(None) is None
    assert monthly_objective_cents(_settings("annual")) is None
    assert monthly_objective_cents(_settings("monthly", monthly={})) is None
    assert annual_objective_cents(None) is None


def test_cents_to_eur_formats_with_thin_spaces() -> None:
    assert cents_to_eur(0) == "0 €"
    assert cents_to_eur(99) == "0 €"
    assert cents_to_eur(100) == "1 €"
    assert cents_to_eur(123_456_00) == "123 456 €"
    assert cents_to_eur(1_234_567_00) == "1 234 567 €"


class TestEurStrToCents:
    def test_empty_or_none(self) -> None:
        assert _eur_str_to_cents(None) is None
        assert _eur_str_to_cents("") is None
        assert _eur_str_to_cents("   ") is None

    def test_plain_integer(self) -> None:
        assert _eur_str_to_cents("80000") == 80_000_00

    def test_with_spaces_and_currency(self) -> None:
        assert _eur_str_to_cents("80 000 €") == 80_000_00
        assert _eur_str_to_cents(" 80 000€  ") == 80_000_00

    def test_french_decimal_comma(self) -> None:
        assert _eur_str_to_cents("80,50") == 80_50

    def test_dot_decimal(self) -> None:
        assert _eur_str_to_cents("80.50") == 80_50

    def test_invalid_returns_none(self) -> None:
        assert _eur_str_to_cents("abc") is None
        assert _eur_str_to_cents("12k") is None

    def test_negative_clamped_to_zero(self) -> None:
        assert _eur_str_to_cents("-100") == 0
