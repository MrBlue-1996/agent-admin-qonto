"""Tests des helpers d'extraction d'ID dans qonto_invoices.py / qonto_quotes.py.

Les hooks de sync eux-mêmes (`fire_and_forget_sync_*`) lancent un asyncio.Task
qui contacte le proxy WebSocket — pas testable proprement en unitaire. On
valide juste qu'on extrait correctement les IDs des payloads Qonto pour les
passer au hook.
"""

from src.agent.tools.qonto_invoices import _extract_invoice_id
from src.agent.tools.qonto_quotes import (
    _extract_invoice_id_from_quote_validation,
    _extract_quote_id,
)


def test_extract_invoice_id_from_create_payload() -> None:
    payload = {"client_invoice": {"id": "inv-123", "number": "FA-001"}}
    assert _extract_invoice_id(payload) == "inv-123"


def test_extract_invoice_id_returns_none_on_empty_payload() -> None:
    assert _extract_invoice_id(None) is None
    assert _extract_invoice_id({}) is None


def test_extract_invoice_id_returns_none_when_no_client_invoice_key() -> None:
    # Format inattendu — la fonction reste robuste.
    assert _extract_invoice_id({"foo": "bar"}) is None


def test_extract_invoice_id_handles_int_id() -> None:
    payload = {"client_invoice": {"id": 42}}
    assert _extract_invoice_id(payload) == "42"


def test_extract_quote_id_from_create_payload() -> None:
    payload = {"quote": {"id": "q-1", "number": "D-001"}}
    assert _extract_quote_id(payload) == "q-1"


def test_extract_quote_id_returns_none_on_empty_payload() -> None:
    assert _extract_quote_id(None) is None
    assert _extract_quote_id({}) is None
    assert _extract_quote_id({"client_invoice": {"id": "x"}}) is None  # mauvaise clé


def test_extract_invoice_id_from_quote_validation_nested() -> None:
    # qonto_validate_quote renvoie {"invoice": {"client_invoice": {...}}}.
    payload = {"validated": True, "quote_id": "q-1", "invoice": {"client_invoice": {"id": "inv-9"}}}
    assert _extract_invoice_id_from_quote_validation(payload) == "inv-9"


def test_extract_invoice_id_from_quote_validation_flat() -> None:
    # Variante : "invoice" pointe directement sur l'objet facture (sans wrapper).
    payload = {"validated": True, "quote_id": "q-1", "invoice": {"id": "inv-7"}}
    assert _extract_invoice_id_from_quote_validation(payload) == "inv-7"


def test_extract_invoice_id_from_quote_validation_returns_none_on_missing_invoice() -> None:
    assert _extract_invoice_id_from_quote_validation(None) is None
    assert _extract_invoice_id_from_quote_validation({}) is None
    assert _extract_invoice_id_from_quote_validation({"validated": True, "quote_id": "q-1"}) is None
