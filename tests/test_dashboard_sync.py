"""Tests des helpers de mapping payload Qonto → snapshot."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.sync import _link_invoices_to_quotes
from src.dashboard.sync_mapping import (
    _apply_invoice_fields,
    _apply_quote_fields,
    _invoice_ids_from_quote_raw,
    _ref_id,
)
from src.models import InvoiceSnapshot, QuoteSnapshot, Tenant


def test_ref_id_flat() -> None:
    assert _ref_id({"client_id": "abc"}, "client", "client_id") == "abc"


def test_ref_id_nested() -> None:
    assert _ref_id({"client": {"id": "abc", "name": "X"}}, "client", "client_id") == "abc"


def test_ref_id_first_match_wins() -> None:
    # Si le format imbriqué est présent, on le prend en premier.
    raw = {"client": {"id": "nested"}, "client_id": "flat"}
    assert _ref_id(raw, "client", "client_id") == "nested"


def test_ref_id_skips_empty_dict() -> None:
    # Un objet imbriqué sans `id` ne doit pas masquer le fallback plat.
    raw = {"client": {"name": "X"}, "client_id": "flat"}
    assert _ref_id(raw, "client", "client_id") == "flat"


def test_ref_id_missing() -> None:
    assert _ref_id({}, "client", "client_id") is None


def test_ref_id_none_values() -> None:
    assert _ref_id({"client": None, "client_id": None}, "client", "client_id") is None


def test_apply_invoice_fields_flat_payload() -> None:
    """Payload Qonto avec client_id / quote_id à plat."""
    snapshot = InvoiceSnapshot(tenant_id=uuid.uuid4(), qonto_id="inv-1")
    raw = {
        "number": "F-2026-001",
        "client_id": "client-123",
        "quote_id": "quote-456",
        "issue_date": "2026-04-01",
        "due_date": "2026-04-30",
        "total_amount": {"value": "1200.00", "currency": "EUR"},
        "total_amount_excluding_vat": {"value": "1000.00", "currency": "EUR"},
        "status": "unpaid",
    }
    _apply_invoice_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.client_qonto_id == "client-123"
    assert snapshot.qonto_quote_id == "quote-456"
    assert snapshot.qonto_number == "F-2026-001"
    assert snapshot.amount_ht_cents == 100_000
    assert snapshot.amount_ttc_cents == 120_000


def test_apply_invoice_fields_nested_payload() -> None:
    """Payload Qonto avec client / quote imbriqués sous des objets."""
    snapshot = InvoiceSnapshot(tenant_id=uuid.uuid4(), qonto_id="inv-2")
    raw = {
        "number": "F-2026-002",
        "client": {"id": "client-abc", "name": "FREGATE AGENCY"},
        "quote": {"id": "quote-xyz", "number": "D-2026-007"},
        "issue_date": "2026-04-15",
        "total_amount": {"value": "500.00", "currency": "EUR"},
        "status": "paid",
    }
    _apply_invoice_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.client_qonto_id == "client-abc"
    assert snapshot.qonto_quote_id == "quote-xyz"


def test_apply_invoice_fields_source_quote_id_fallback() -> None:
    """Ancien nom `source_quote_id` reste pris en charge."""
    snapshot = InvoiceSnapshot(tenant_id=uuid.uuid4(), qonto_id="inv-3")
    raw = {
        "number": "F-2026-003",
        "client_id": "c1",
        "source_quote_id": "q-legacy",
        "issue_date": "2026-04-10",
        "total_amount": {"value": "100.00", "currency": "EUR"},
        "status": "draft",
    }
    _apply_invoice_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.qonto_quote_id == "q-legacy"


def test_apply_invoice_fields_no_client_no_quote() -> None:
    """Pas de référence → NULL, pas d'erreur."""
    snapshot = InvoiceSnapshot(tenant_id=uuid.uuid4(), qonto_id="inv-4")
    raw = {
        "number": "F-2026-004",
        "issue_date": "2026-04-20",
        "total_amount": {"value": "50.00", "currency": "EUR"},
        "status": "unpaid",
    }
    _apply_invoice_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.client_qonto_id is None
    assert snapshot.qonto_quote_id is None


def test_apply_quote_fields_flat_payload() -> None:
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-1")
    raw = {
        "number": "D-2026-001",
        "client_id": "client-123",
        "issue_date": "2026-03-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "pending",
        "converted_invoice_id": "inv-789",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.client_qonto_id == "client-123"
    assert snapshot.converted_invoice_qonto_id == "inv-789"


def test_apply_quote_fields_nested_payload() -> None:
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-2")
    raw = {
        "number": "D-2026-002",
        "client": {"id": "client-abc"},
        "invoice": {"id": "inv-xyz"},
        "issue_date": "2026-03-15",
        "total_amount": {"value": "800.00", "currency": "EUR"},
        "status": "accepted",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.client_qonto_id == "client-abc"
    assert snapshot.converted_invoice_qonto_id == "inv-xyz"


def test_apply_quote_fields_invoice_ids_list() -> None:
    """Format réel Qonto : `invoice_ids` est une liste."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-3")
    raw = {
        "number": "D-2026-003",
        "client": {"id": "client-1"},
        "invoice_ids": ["inv-first", "inv-second"],
        "issue_date": "2026-03-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "approved",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.converted_invoice_qonto_id == "inv-first"


def test_apply_quote_fields_empty_invoice_ids_list() -> None:
    """Liste vide → on tombe sur le fallback (qui est lui-même vide ici)."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-4")
    raw = {
        "number": "D-2026-004",
        "client": {"id": "client-1"},
        "invoice_ids": [],
        "issue_date": "2026-03-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "pending",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.converted_invoice_qonto_id is None


def test_invoice_ids_from_quote_raw_handles_non_list() -> None:
    """Si Qonto renvoie quelque chose d'imprévu, on retourne []."""
    assert _invoice_ids_from_quote_raw({"invoice_ids": None}) == []
    assert _invoice_ids_from_quote_raw({"invoice_ids": "not-a-list"}) == []
    assert _invoice_ids_from_quote_raw({}) == []
    assert _invoice_ids_from_quote_raw({"invoice_ids": ["a", None, "b", ""]}) == ["a", "b"]


@pytest.mark.asyncio
async def test_link_invoices_to_quotes_sets_qonto_quote_id(db_session: AsyncSession) -> None:
    """Vérifie qu'on peuple bien InvoiceSnapshot.qonto_quote_id à partir des invoice_ids."""
    tenant = Tenant(name="Acme", onboarding_step="active")
    db_session.add(tenant)
    await db_session.commit()

    # Deux factures existantes, sans liaison devis
    inv1 = InvoiceSnapshot(
        tenant_id=tenant.id,
        qonto_id="inv-1",
        qonto_number="F-001",
        status="paid",
        amount_ht_cents=10000,
        amount_ttc_cents=12000,
        synced_at=datetime.now(UTC),
    )
    inv2 = InvoiceSnapshot(
        tenant_id=tenant.id,
        qonto_id="inv-2",
        qonto_number="F-002",
        status="unpaid",
        amount_ht_cents=20000,
        amount_ttc_cents=24000,
        synced_at=datetime.now(UTC),
    )
    db_session.add_all([inv1, inv2])
    await db_session.commit()

    raw_quotes = [
        {"id": "quote-A", "invoice_ids": ["inv-1"]},
        {"id": "quote-B", "invoice_ids": ["inv-2", "inv-unknown"]},
        {"id": "quote-C", "invoice_ids": []},
    ]
    await _link_invoices_to_quotes(db_session, tenant.id, raw_quotes)

    refreshed1 = (
        await db_session.execute(select(InvoiceSnapshot).where(InvoiceSnapshot.qonto_id == "inv-1"))
    ).scalar_one()
    refreshed2 = (
        await db_session.execute(select(InvoiceSnapshot).where(InvoiceSnapshot.qonto_id == "inv-2"))
    ).scalar_one()

    assert refreshed1.qonto_quote_id == "quote-A"
    assert refreshed2.qonto_quote_id == "quote-B"


def test_apply_quote_fields_captures_header() -> None:
    """Le champ `header` du payload Qonto est posé sur le snapshot."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-1")
    raw = {
        "number": "D-2026-001",
        "issue_date": "2026-04-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "accepted",
        "header": "Vidéo institutionnelle Q2",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.header == "Vidéo institutionnelle Q2"


def test_apply_quote_fields_header_missing_stays_none() -> None:
    """Si Qonto ne renvoie pas `header`, le snapshot a `header = None`."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-2")
    raw = {
        "number": "D-2026-002",
        "issue_date": "2026-04-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "accepted",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.header is None
