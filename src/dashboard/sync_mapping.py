"""Interprétation des payloads Qonto → champs de snapshot (transformations pures)."""

from datetime import date, datetime
from typing import Any

from src.models.dashboard import InvoiceSnapshot, QuoteSnapshot


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _amount_to_cents(value: Any) -> int:
    """Convertit un montant Qonto (str ou dict {value, currency}) en cents."""
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return 0
    try:
        return int(round(float(value) * 100))
    except (ValueError, TypeError):
        return 0


def _ht_cents_from_invoice(raw: dict[str, Any]) -> int:
    """Cherche le montant HT dans plusieurs champs possibles de l'API Qonto."""
    for key in ("total_amount_excluding_vat", "total_amount_excluding_taxes", "subtotal"):
        if key in raw:
            return _amount_to_cents(raw[key])
    # Fallback : si pas de TVA détaillée, on suppose HT == TTC (ex : franchise TVA).
    return _amount_to_cents(raw.get("total_amount"))


def _currency_from_raw(raw: dict[str, Any]) -> str:
    total = raw.get("total_amount")
    if isinstance(total, dict):
        return total.get("currency", "EUR")
    return raw.get("currency", "EUR")


def _ref_id(raw: dict[str, Any], *keys: str) -> str | None:
    """Cherche un id de référence sur plusieurs noms de champs possibles.

    Qonto renvoie parfois une référence à plat (``"client_id": "abc"``) et
    parfois imbriquée sous un objet (``"client": {"id": "abc", ...}``).
    Cette fonction accepte les deux et tente chaque clé jusqu'à trouver une
    valeur non vide.
    """
    for key in keys:
        value = raw.get(key)
        if isinstance(value, dict):
            inner = value.get("id")
            if inner:
                return str(inner)
        elif value:
            return str(value)
    return None


def _apply_invoice_fields(snapshot: InvoiceSnapshot, raw: dict[str, Any], now: datetime) -> None:
    """Met à jour tous les champs d'un InvoiceSnapshot depuis le payload Qonto."""
    snapshot.qonto_number = raw.get("number")
    snapshot.qonto_quote_id = _ref_id(raw, "quote", "quote_id", "source_quote_id")
    snapshot.client_qonto_id = _ref_id(raw, "client", "client_id")
    snapshot.issue_date = _parse_date(raw.get("issue_date"))
    snapshot.due_date = _parse_date(raw.get("due_date"))
    snapshot.paid_at = _parse_date(raw.get("paid_at"))
    snapshot.amount_ht_cents = _ht_cents_from_invoice(raw)
    snapshot.amount_ttc_cents = _amount_to_cents(raw.get("total_amount"))
    snapshot.currency = _currency_from_raw(raw)
    snapshot.status = raw.get("status", "unpaid")
    snapshot.invoice_url = raw.get("invoice_url") or raw.get("pdf_url")
    snapshot.synced_at = now


def _invoice_ids_from_quote_raw(raw: dict[str, Any]) -> list[str]:
    """Liste des ids de factures Qonto issues d'un devis.

    Qonto renvoie `invoice_ids` (liste d'UUIDs) sur le devis. C'est la seule
    direction officielle de la relation devis↔facture — l'objet facture, lui,
    n'a aucun champ pointant vers le devis dont il est issu.
    """
    ids = raw.get("invoice_ids") or []
    if not isinstance(ids, list):
        return []
    return [str(x) for x in ids if x]


def _apply_quote_fields(snapshot: QuoteSnapshot, raw: dict[str, Any], now: datetime) -> None:
    """Met à jour tous les champs d'un QuoteSnapshot depuis le payload Qonto."""
    snapshot.qonto_number = raw.get("number")
    snapshot.client_qonto_id = _ref_id(raw, "client", "client_id")
    snapshot.issue_date = _parse_date(raw.get("issue_date"))
    snapshot.amount_ht_cents = _ht_cents_from_invoice(raw)
    snapshot.amount_ttc_cents = _amount_to_cents(raw.get("total_amount"))
    snapshot.currency = _currency_from_raw(raw)
    snapshot.status = raw.get("status", "pending")
    invoice_ids = _invoice_ids_from_quote_raw(raw)
    snapshot.converted_invoice_qonto_id = (
        invoice_ids[0] if invoice_ids else _ref_id(raw, "invoice", "converted_invoice_id", "invoice_id")
    )
    snapshot.quote_url = raw.get("quote_url") or raw.get("pdf_url")
    snapshot.header = raw.get("header")
    snapshot.synced_at = now
