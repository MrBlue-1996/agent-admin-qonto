"""Synchronisation Qonto → snapshots locaux.

Le dashboard lit toujours les snapshots, jamais Qonto en direct. On rafraîchit :
  - à chaque action du bot (push immédiat, à câbler dans une tranche suivante),
  - à l'ouverture du dashboard si la dernière synchro est ancienne (background),
  - tous les jours à 6h via un cron (à câbler dans une tranche suivante),
  - à la demande via un bouton "Rafraîchir".

Contrat avec le proxy Railway : on passe par WSCommand, comme tous les autres
appels Qonto. Si le proxy est déconnecté, la synchro échoue et on garde la
copie précédente.
"""

import logging
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.dashboard import (
    ClientSnapshot,
    DashboardSyncState,
    InvoiceSnapshot,
    QuoteSnapshot,
)
from src.websocket.protocol import WSCommand
from src.websocket.server import ws_manager

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MAX_PAGES = 200  # garde-fou : 20 000 entrées max par tenant


def _is_qonto_not_found(error: Any) -> bool:
    """Qonto renvoie 404 sur /client_invoices quand l'organisation n'a jamais
    utilisé le module Factures (ou /clients sans clients enregistrés). Pour
    nous, ce n'est pas une vraie erreur — juste « 0 résultat »."""
    if isinstance(error, str) and "404" in error and "not_found" in error:
        return True
    if isinstance(error, dict) and error.get("status") == 404:
        return True
    return False


async def _fetch_pages(tenant_id: str, endpoint: str, key: str) -> list[dict[str, Any]] | None:
    """Récupère toutes les pages d'un endpoint Qonto. Retourne None si erreur,
    [] si l'endpoint répond 404 (= ressource jamais utilisée par le tenant)."""
    items: list[dict[str, Any]] = []
    page = 1
    while page <= _MAX_PAGES:
        command = WSCommand(
            id=str(uuid.uuid4()),
            method="GET",
            endpoint=endpoint,
            query={"page": str(page), "per_page": str(_PAGE_SIZE)},
        )
        response = await ws_manager.send_command(tenant_id, command)
        if response.error:
            if _is_qonto_not_found(response.error):
                logger.info(
                    "dashboard sync: %s returned 404 for tenant=%s — treating as empty list",
                    endpoint,
                    tenant_id,
                )
                return []
            logger.warning(
                "dashboard sync: error fetching %s page %d for tenant=%s: %s",
                endpoint,
                page,
                tenant_id,
                response.error,
            )
            return None
        data = response.data or {}
        batch = data.get(key) or []
        items.extend(batch)
        meta = data.get("meta") or {}
        next_page = meta.get("next_page")
        if not next_page or len(batch) < _PAGE_SIZE:
            break
        page = int(next_page)
    return items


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


async def sync_invoices(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> int | None:
    """Resync les factures du tenant. Retourne le nombre de factures synchronisées,
    ou None en cas d'erreur de communication avec le proxy.
    """
    raw_invoices = await _fetch_pages(tenant_id, "/client_invoices", "client_invoices")
    if raw_invoices is None:
        return None

    await db.execute(delete(InvoiceSnapshot).where(InvoiceSnapshot.tenant_id == tenant_uuid))

    now = datetime.now(UTC)
    for raw in raw_invoices:
        snapshot = InvoiceSnapshot(
            tenant_id=tenant_uuid,
            qonto_id=str(raw.get("id", "")),
            qonto_number=raw.get("number"),
            qonto_quote_id=raw.get("quote_id") or raw.get("source_quote_id"),
            client_qonto_id=raw.get("client_id"),
            issue_date=_parse_date(raw.get("issue_date")),
            due_date=_parse_date(raw.get("due_date")),
            paid_at=_parse_date(raw.get("paid_at")),
            amount_ht_cents=_ht_cents_from_invoice(raw),
            amount_ttc_cents=_amount_to_cents(raw.get("total_amount")),
            currency=(raw.get("total_amount") or {}).get("currency", "EUR")
            if isinstance(raw.get("total_amount"), dict)
            else raw.get("currency", "EUR"),
            status=raw.get("status", "unpaid"),
            invoice_url=raw.get("invoice_url") or raw.get("pdf_url"),
            synced_at=now,
        )
        db.add(snapshot)

    await db.commit()
    return len(raw_invoices)


async def sync_clients(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> int | None:
    """Resync les clients du tenant."""
    raw_clients = await _fetch_pages(tenant_id, "/clients", "clients")
    if raw_clients is None:
        return None

    await db.execute(delete(ClientSnapshot).where(ClientSnapshot.tenant_id == tenant_uuid))

    now = datetime.now(UTC)
    for raw in raw_clients:
        # Les clients Qonto ont un nom selon leur type (entreprise vs particulier).
        name = (
            raw.get("name")
            or raw.get("organization_name")
            or " ".join(filter(None, [raw.get("first_name"), raw.get("last_name")]))
            or "—"
        )
        snapshot = ClientSnapshot(
            tenant_id=tenant_uuid,
            qonto_id=str(raw.get("id", "")),
            name=name.strip() or "—",
            email=raw.get("email"),
            synced_at=now,
        )
        db.add(snapshot)

    await db.commit()
    return len(raw_clients)


async def sync_quotes(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> int | None:
    """Resync les devis du tenant. Retourne le nombre de devis synchronisés,
    ou None en cas d'erreur de communication avec le proxy.

    Sert au calcul du taux de conversion (devis envoyés → factures issues).
    """
    raw_quotes = await _fetch_pages(tenant_id, "/quotes", "quotes")
    if raw_quotes is None:
        return None

    await db.execute(delete(QuoteSnapshot).where(QuoteSnapshot.tenant_id == tenant_uuid))

    now = datetime.now(UTC)
    for raw in raw_quotes:
        snapshot = QuoteSnapshot(
            tenant_id=tenant_uuid,
            qonto_id=str(raw.get("id", "")),
            qonto_number=raw.get("number"),
            client_qonto_id=raw.get("client_id"),
            issue_date=_parse_date(raw.get("issue_date")),
            amount_ht_cents=_ht_cents_from_invoice(raw),
            amount_ttc_cents=_amount_to_cents(raw.get("total_amount")),
            currency=(raw.get("total_amount") or {}).get("currency", "EUR")
            if isinstance(raw.get("total_amount"), dict)
            else raw.get("currency", "EUR"),
            status=raw.get("status", "pending"),
            converted_invoice_qonto_id=raw.get("converted_invoice_id") or raw.get("invoice_id"),
            quote_url=raw.get("quote_url") or raw.get("pdf_url"),
            synced_at=now,
        )
        db.add(snapshot)

    await db.commit()
    return len(raw_quotes)


async def sync_full(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> dict[str, Any]:
    """Resync complet : factures + clients + devis. Met à jour DashboardSyncState."""
    invoices_count = await sync_invoices(tenant_id, db, tenant_uuid)
    clients_count = await sync_clients(tenant_id, db, tenant_uuid)
    quotes_count = await sync_quotes(tenant_id, db, tenant_uuid)

    state = await db.get(DashboardSyncState, tenant_uuid)
    if state is None:
        state = DashboardSyncState(tenant_id=tenant_uuid)
        db.add(state)

    if invoices_count is None or clients_count is None or quotes_count is None:
        state.last_full_sync_error = "Proxy déconnecté ou erreur API Qonto"
    else:
        state.last_full_sync_at = datetime.now(UTC)
        state.last_full_sync_error = None

    await db.commit()
    return {
        "invoices_count": invoices_count,
        "clients_count": clients_count,
        "quotes_count": quotes_count,
        "ok": invoices_count is not None and clients_count is not None and quotes_count is not None,
    }
