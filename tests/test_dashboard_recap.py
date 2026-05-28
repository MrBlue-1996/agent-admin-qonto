"""Tests du module récap mensuel : calcul + formatage du message + dedup."""

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.recap import compute_recap
from src.dashboard.recap_format import (
    OverdueLine,
    RecapData,
    format_recap_message,
    is_inactive_month,
)
from src.models import ClientSnapshot, DashboardSettings, InvoiceSnapshot, QuoteSnapshot, Tenant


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
    ht_cents: int = 1_000,
    ttc_cents: int | None = None,
    due: date | None = None,
    qonto_number: str = "F-001",
    client_qonto_id: str | None = None,
) -> InvoiceSnapshot:
    return InvoiceSnapshot(
        tenant_id=tenant_id,
        qonto_id=str(uuid.uuid4()),
        qonto_number=qonto_number,
        client_qonto_id=client_qonto_id,
        issue_date=issue,
        due_date=due,
        amount_ht_cents=ht_cents,
        amount_ttc_cents=ttc_cents if ttc_cents is not None else ht_cents,
        status=status,
        synced_at=datetime.now(UTC),
    )


def _quote(
    tenant_id: uuid.UUID,
    *,
    status: str,
    issue: date,
) -> QuoteSnapshot:
    return QuoteSnapshot(
        tenant_id=tenant_id,
        qonto_id=str(uuid.uuid4()),
        qonto_number="D-001",
        issue_date=issue,
        amount_ht_cents=1_000,
        amount_ttc_cents=1_000,
        status=status,
        synced_at=datetime.now(UTC),
    )


def _client(tenant_id: uuid.UUID, *, qonto_id: str, name: str) -> ClientSnapshot:
    return ClientSnapshot(
        tenant_id=tenant_id,
        qonto_id=qonto_id,
        name=name,
        synced_at=datetime.now(UTC),
    )


# -------- is_inactive_month --------


def test_inactive_month_when_all_zero() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=0,
        ca_n_minus_1_cents=0,
        delta_pct=None,
        devis_envoyes=0,
        devis_en_attente=0,
        factures_payees=0,
        ca_ytd_cents=0,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    assert is_inactive_month(recap) is True


def test_active_month_when_at_least_one_invoice_paid() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=10_000,
        ca_n_minus_1_cents=0,
        delta_pct=None,
        devis_envoyes=0,
        devis_en_attente=0,
        factures_payees=1,
        ca_ytd_cents=10_000,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    assert is_inactive_month(recap) is False


def test_active_month_when_at_least_one_quote_sent() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=0,
        ca_n_minus_1_cents=0,
        delta_pct=None,
        devis_envoyes=2,
        devis_en_attente=2,
        factures_payees=0,
        ca_ytd_cents=0,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    assert is_inactive_month(recap) is False


# -------- format_recap_message --------


def test_format_recap_full_message_matches_plan_example() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=680_000,  # 6 800 €
        ca_n_minus_1_cents=520_000,
        delta_pct=31,
        devis_envoyes=4,
        devis_en_attente=2,
        factures_payees=3,
        ca_ytd_cents=4_210_000,  # 42 100 €
        objectif_annuel_cents=6_000_000,
        pct_objectif=70,
        overdues=[OverdueLine(number="FAC-018", client_name="KSA", days_overdue=12)],
    )
    msg = format_recap_message(recap, "https://dashboard.bot.yannick.tech")
    assert "Récap de mai 2026" in msg
    assert "6 800 €" in msg
    assert "vs mai 2025 : 5 200 €, +31%" in msg
    assert "Devis envoyés : 4 (2 en attente)" in msg
    assert "Factures payées : 3" in msg
    assert "42 100 €" in msg
    assert "70% de ton objectif annuel" in msg
    assert "FAC-018 KSA en retard depuis 12 jours" in msg
    assert "https://dashboard.bot.yannick.tech" in msg


def test_format_recap_hides_n_minus_1_when_no_history() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=10_000,
        ca_n_minus_1_cents=0,
        delta_pct=None,
        devis_envoyes=1,
        devis_en_attente=0,
        factures_payees=1,
        ca_ytd_cents=10_000,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    msg = format_recap_message(recap, "https://x.test")
    assert "vs mai 2025" not in msg
    # Pas d'objectif → pas de mention de pourcentage YTD.
    assert "% de ton objectif" not in msg


def test_format_recap_hides_devis_en_attente_when_zero() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=10_000,
        ca_n_minus_1_cents=0,
        delta_pct=None,
        devis_envoyes=2,
        devis_en_attente=0,
        factures_payees=1,
        ca_ytd_cents=10_000,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    msg = format_recap_message(recap, "https://x.test")
    assert "Devis envoyés : 2\n" in msg
    assert "en attente" not in msg


def test_format_recap_negative_delta_shows_minus_sign() -> None:
    recap = RecapData(
        year=2026,
        month=5,
        ca_encaisse_cents=400_000,
        ca_n_minus_1_cents=500_000,
        delta_pct=-20,
        devis_envoyes=1,
        devis_en_attente=0,
        factures_payees=2,
        ca_ytd_cents=400_000,
        objectif_annuel_cents=None,
        pct_objectif=None,
    )
    msg = format_recap_message(recap, "https://x.test")
    # Pas de "+" devant un négatif, et pas de "+-".
    assert "-20%" in msg
    assert "+-" not in msg


# -------- compute_recap (DB) --------


@pytest.mark.asyncio
async def test_compute_recap_sums_ca_encaisse_only_for_paid_in_month(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 30)

    db_session.add_all(
        [
            # En mai 2026, payée — compte
            _invoice(tenant_id, status="paid", issue=date(2026, 5, 10), ht_cents=10_000),
            # En mai 2026, unpaid — ne compte PAS dans CA encaissé
            _invoice(tenant_id, status="unpaid", issue=date(2026, 5, 15), ht_cents=999_999),
            # En avril 2026, payée — hors mois
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 30), ht_cents=999_999),
            # En mai 2025, payée — pour le N-1
            _invoice(tenant_id, status="paid", issue=date(2025, 5, 10), ht_cents=8_000),
        ]
    )
    await db_session.commit()

    recap = await compute_recap(db_session, tenant_id, year=2026, month=5, today=today)
    assert recap.ca_encaisse_cents == 10_000
    assert recap.ca_n_minus_1_cents == 8_000
    # delta = (10000 - 8000)/8000 * 100 = 25
    assert recap.delta_pct == 25


@pytest.mark.asyncio
async def test_compute_recap_counts_quotes_and_paid_invoices(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 30)

    db_session.add_all(
        [
            _quote(tenant_id, status="pending", issue=date(2026, 5, 5)),
            _quote(tenant_id, status="accepted", issue=date(2026, 5, 6)),
            _quote(tenant_id, status="draft", issue=date(2026, 5, 7)),  # exclu
            _quote(tenant_id, status="pending", issue=date(2026, 4, 1)),  # hors mois
            _invoice(tenant_id, status="paid", issue=date(2026, 5, 10), ht_cents=1_000),
            _invoice(tenant_id, status="paid", issue=date(2026, 5, 20), ht_cents=2_000),
        ]
    )
    await db_session.commit()

    recap = await compute_recap(db_session, tenant_id, year=2026, month=5, today=today)
    assert recap.devis_envoyes == 2  # pending + accepted, draft exclu, hors-mois exclu
    assert recap.devis_en_attente == 1  # pending only
    assert recap.factures_payees == 2


@pytest.mark.asyncio
async def test_compute_recap_includes_overdue_invoices_with_client_join(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 30)

    db_session.add_all(
        [
            _client(tenant_id, qonto_id="cli-K", name="KSA"),
            _invoice(
                tenant_id,
                status="unpaid",
                issue=date(2026, 4, 1),
                due=date(2026, 5, 18),
                qonto_number="FAC-018",
                client_qonto_id="cli-K",
            ),
            # Pas de retard — due aujourd'hui.
            _invoice(
                tenant_id,
                status="unpaid",
                issue=date(2026, 5, 1),
                due=date(2026, 5, 30),
                qonto_number="FAC-019",
            ),
        ]
    )
    await db_session.commit()

    recap = await compute_recap(db_session, tenant_id, year=2026, month=5, today=today)
    assert len(recap.overdues) == 1
    assert recap.overdues[0].number == "FAC-018"
    assert recap.overdues[0].client_name == "KSA"
    assert recap.overdues[0].days_overdue == 12  # (5/30 - 5/18) = 12 jours


@pytest.mark.asyncio
async def test_compute_recap_pct_objectif(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 30)

    db_session.add_all(
        [
            DashboardSettings(
                tenant_id=tenant_id,
                objective_mode="annual",
                objective_annual_cents=10_000_000,  # 100 000 €
            ),
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 15), ht_cents=4_210_000),
        ]
    )
    await db_session.commit()

    recap = await compute_recap(db_session, tenant_id, year=2026, month=5, today=today)
    # ca_ytd = 4 210 000 ; objectif = 10 000 000 → 42%
    assert recap.pct_objectif == 42


@pytest.mark.asyncio
async def test_compute_recap_pct_objectif_none_when_objective_not_set(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 30)
    db_session.add(_invoice(tenant_id, status="paid", issue=date(2026, 5, 15), ht_cents=1_000))
    await db_session.commit()

    recap = await compute_recap(db_session, tenant_id, year=2026, month=5, today=today)
    assert recap.pct_objectif is None
    assert recap.objectif_annuel_cents is None
