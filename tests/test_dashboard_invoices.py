"""Tests du listing factures (filtres, scroll infini, statut retard)."""

import uuid
from datetime import UTC, date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.invoices import (
    is_overdue,
    list_clients_for_filter,
    list_invoices,
)
from src.models import ClientSnapshot, InvoiceSnapshot, QuoteSnapshot, Tenant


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
    due: date | None = None,
    qonto_id: str | None = None,
    qonto_number: str = "F-001",
    client_qonto_id: str | None = None,
    qonto_quote_id: str | None = None,
    invoice_url: str | None = None,
    ttc_cents: int = 1_000,
) -> InvoiceSnapshot:
    return InvoiceSnapshot(
        tenant_id=tenant_id,
        qonto_id=qonto_id or str(uuid.uuid4()),
        qonto_number=qonto_number,
        qonto_quote_id=qonto_quote_id,
        client_qonto_id=client_qonto_id,
        issue_date=issue,
        due_date=due,
        amount_ht_cents=ttc_cents,
        amount_ttc_cents=ttc_cents,
        status=status,
        invoice_url=invoice_url,
        synced_at=datetime.now(UTC),
    )


def _quote(
    tenant_id: uuid.UUID,
    *,
    qonto_id: str,
    qonto_number: str = "D-001",
    quote_url: str | None = None,
    header: str | None = None,
) -> QuoteSnapshot:
    return QuoteSnapshot(
        tenant_id=tenant_id,
        qonto_id=qonto_id,
        qonto_number=qonto_number,
        client_qonto_id=None,
        issue_date=date(2026, 1, 1),
        amount_ht_cents=1_000,
        amount_ttc_cents=1_000,
        status="accepted",
        converted_invoice_qonto_id=None,
        quote_url=quote_url,
        header=header,
        synced_at=datetime.now(UTC),
    )


def _client(tenant_id: uuid.UUID, *, qonto_id: str, name: str) -> ClientSnapshot:
    return ClientSnapshot(
        tenant_id=tenant_id,
        qonto_id=qonto_id,
        name=name,
        synced_at=datetime.now(UTC),
    )


# -------- Fonction pure is_overdue --------


def test_is_overdue_unpaid_with_past_due_date_is_overdue() -> None:
    today = date(2026, 5, 8)
    assert is_overdue("unpaid", date(2026, 5, 7), today) is True


def test_is_overdue_unpaid_with_today_due_date_is_not_overdue() -> None:
    today = date(2026, 5, 8)
    # Due le jour même : pas (encore) en retard.
    assert is_overdue("unpaid", today, today) is False


def test_is_overdue_unpaid_with_future_due_date_is_not_overdue() -> None:
    today = date(2026, 5, 8)
    assert is_overdue("unpaid", date(2026, 6, 1), today) is False


def test_is_overdue_paid_is_never_overdue() -> None:
    today = date(2026, 5, 8)
    assert is_overdue("paid", date(2025, 1, 1), today) is False


def test_is_overdue_unpaid_without_due_date_is_not_overdue() -> None:
    today = date(2026, 5, 8)
    assert is_overdue("unpaid", None, today) is False


# -------- list_invoices : filtres et tri --------


@pytest.mark.asyncio
async def test_list_invoices_default_returns_unpaid_and_paid_sorted_desc(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2026, 1, 1), qonto_number="F-A"),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), qonto_number="F-B"),
            _invoice(tenant_id, status="draft", issue=date(2026, 3, 1), qonto_number="F-DRAFT"),
            _invoice(tenant_id, status="canceled", issue=date(2026, 2, 1), qonto_number="F-CANCEL"),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, today=today)
    numbers = [r.invoice.qonto_number for r in rows]
    # draft + canceled exclus, et tri par issue_date décroissante.
    assert numbers == ["F-B", "F-A"]


@pytest.mark.asyncio
async def test_list_invoices_status_overdue_returns_only_unpaid_past_due(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), due=date(2026, 5, 7), qonto_number="LATE"),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), due=date(2026, 5, 8), qonto_number="TODAY"),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), due=None, qonto_number="NO-DUE"),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 1), due=date(2026, 1, 1), qonto_number="PAID"),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, status="overdue", today=today)
    assert [r.invoice.qonto_number for r in rows] == ["LATE"]
    assert all(r.is_overdue for r in rows)


@pytest.mark.asyncio
async def test_list_invoices_status_paid(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 1), qonto_number="P1"),
            _invoice(tenant_id, status="unpaid", issue=date(2026, 4, 1), qonto_number="U1"),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, status="paid", today=today)
    assert [r.invoice.qonto_number for r in rows] == ["P1"]


@pytest.mark.asyncio
async def test_list_invoices_filter_by_client(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _client(tenant_id, qonto_id="cli-A", name="Acme"),
            _client(tenant_id, qonto_id="cli-B", name="Beta"),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 1), client_qonto_id="cli-A", qonto_number="A1"),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 2), client_qonto_id="cli-B", qonto_number="B1"),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, client_qonto_id="cli-A", today=today)
    assert [r.invoice.qonto_number for r in rows] == ["A1"]
    assert rows[0].client_name == "Acme"


@pytest.mark.asyncio
async def test_list_invoices_search_matches_invoice_number_or_client_name(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _client(tenant_id, qonto_id="cli-1", name="Boulangerie Marie"),
            _client(tenant_id, qonto_id="cli-2", name="Studio Karata"),
            _invoice(
                tenant_id, status="paid", issue=date(2026, 4, 1), client_qonto_id="cli-1", qonto_number="FAC-2026-042"
            ),
            _invoice(
                tenant_id, status="paid", issue=date(2026, 4, 2), client_qonto_id="cli-2", qonto_number="FAC-2026-099"
            ),
        ]
    )
    await db_session.commit()

    # Recherche partielle sur le nom client.
    rows = await list_invoices(db_session, tenant_id, search="karata", today=today)
    assert len(rows) == 1
    assert rows[0].invoice.qonto_number == "FAC-2026-099"

    # Recherche sur le numéro de facture.
    rows = await list_invoices(db_session, tenant_id, search="042", today=today)
    assert len(rows) == 1
    assert rows[0].invoice.qonto_number == "FAC-2026-042"


@pytest.mark.asyncio
async def test_list_invoices_search_matches_quote_number(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _quote(tenant_id, qonto_id="q-1", qonto_number="DEV-2026-007"),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 1),
                qonto_quote_id="q-1",
                qonto_number="FAC-A",
            ),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 2), qonto_number="FAC-B"),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, search="DEV-2026-007", today=today)
    assert len(rows) == 1
    assert rows[0].invoice.qonto_number == "FAC-A"
    assert rows[0].quote_number == "DEV-2026-007"


@pytest.mark.asyncio
async def test_list_invoices_pagination(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [_invoice(tenant_id, status="paid", issue=date(2026, m, 1), qonto_number=f"F-{m:02d}") for m in range(1, 6)]
    )
    await db_session.commit()

    page1 = await list_invoices(db_session, tenant_id, offset=0, limit=2, today=today)
    page2 = await list_invoices(db_session, tenant_id, offset=2, limit=2, today=today)
    page3 = await list_invoices(db_session, tenant_id, offset=4, limit=2, today=today)

    assert [r.invoice.qonto_number for r in page1] == ["F-05", "F-04"]
    assert [r.invoice.qonto_number for r in page2] == ["F-03", "F-02"]
    assert [r.invoice.qonto_number for r in page3] == ["F-01"]


@pytest.mark.asyncio
async def test_list_invoices_includes_invoice_url_and_quote_join(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _quote(tenant_id, qonto_id="q-1", qonto_number="D-007", quote_url="https://q.qonto.com/q-1"),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 1),
                qonto_quote_id="q-1",
                qonto_number="F-A",
                invoice_url="https://q.qonto.com/inv-A",
            ),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, today=today)
    assert len(rows) == 1
    row = rows[0]
    assert row.invoice.invoice_url == "https://q.qonto.com/inv-A"
    assert row.quote_number == "D-007"
    assert row.quote_url == "https://q.qonto.com/q-1"


@pytest.mark.asyncio
async def test_list_invoices_includes_quote_header(db_session: AsyncSession) -> None:
    """`list_invoices` renvoie le header du devis joint dans `quote_header`."""
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _quote(tenant_id, qonto_id="q-WITH", qonto_number="D-WITH", header="Vidéo TikTok"),
            _quote(tenant_id, qonto_id="q-NULL", qonto_number="D-NULL", header=None),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 1),
                qonto_number="F-WITH",
                qonto_quote_id="q-WITH",
            ),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 2),
                qonto_number="F-NULL",
                qonto_quote_id="q-NULL",
            ),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 3),
                qonto_number="F-NODEVIS",
                qonto_quote_id=None,
            ),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, today=today)
    by_num = {r.invoice.qonto_number: r for r in rows}

    assert by_num["F-WITH"].quote_header == "Vidéo TikTok"
    assert by_num["F-NULL"].quote_header is None
    assert by_num["F-NODEVIS"].quote_header is None


# -------- list_clients_for_filter --------


@pytest.mark.asyncio
async def test_list_clients_for_filter_only_clients_with_invoices(db_session: AsyncSession) -> None:
    tenant_id = await _seed_tenant(db_session)

    db_session.add_all(
        [
            _client(tenant_id, qonto_id="cli-A", name="Alpha"),
            _client(tenant_id, qonto_id="cli-B", name="Beta"),
            _client(tenant_id, qonto_id="cli-Z", name="Zeta sans facture"),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 1), client_qonto_id="cli-A"),
            _invoice(tenant_id, status="paid", issue=date(2026, 4, 1), client_qonto_id="cli-B"),
        ]
    )
    await db_session.commit()

    clients = await list_clients_for_filter(db_session, tenant_id)
    # Trié alpha, et "Zeta sans facture" exclu.
    assert clients == [("cli-A", "Alpha"), ("cli-B", "Beta")]
