"""Tests des helpers de mapping payload Qonto → snapshot."""

import uuid
from datetime import UTC, datetime

from src.dashboard.sync import _apply_invoice_fields, _apply_quote_fields, _ref_id
from src.models import InvoiceSnapshot, QuoteSnapshot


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
