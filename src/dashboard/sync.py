"""Synchronisation Qonto → snapshots locaux.

Le dashboard lit toujours les snapshots, jamais Qonto en direct. On rafraîchit :
  - à chaque action du bot (push immédiat via `fire_and_forget_sync_invoice`
    / `fire_and_forget_sync_quote` câblés dans les agent tools),
  - à l'ouverture du dashboard si la dernière synchro est ancienne (background),
  - tous les jours à 6h via un cron (lifespan loop dans src/main.py),
  - à la demande via un bouton "Rafraîchir".

Contrat avec le proxy Railway : on passe par WSCommand, comme tous les autres
appels Qonto. Si le proxy est déconnecté, la synchro échoue silencieusement
et on garde la copie précédente — le cron 6h rattrapera.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.sync_fetch import _fetch_pages, _is_qonto_not_found
from src.dashboard.sync_mapping import (
    _apply_invoice_fields,
    _apply_quote_fields,
    _invoice_ids_from_quote_raw,
)
from src.db import async_session_factory
from src.models.dashboard import (
    ClientSnapshot,
    DashboardSyncState,
    InvoiceSnapshot,
    QuoteSnapshot,
)
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)


async def sync_invoices(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> int | None:
    """Resync les factures du tenant. Retourne le nombre de factures synchronisées,
    ou None en cas d'erreur de communication avec le proxy.
    """
    raw_invoices = await _fetch_pages(tenant_id, "/client_invoices", "client_invoices")
    if raw_invoices is None:
        return None

    if raw_invoices:
        logger.info(
            "dashboard sync_invoices tenant=%s sample keys=%s",
            tenant_id,
            sorted(raw_invoices[0].keys()),
        )

    await db.execute(delete(InvoiceSnapshot).where(InvoiceSnapshot.tenant_id == tenant_uuid))

    now = datetime.now(UTC)
    for raw in raw_invoices:
        snapshot = InvoiceSnapshot(tenant_id=tenant_uuid, qonto_id=str(raw.get("id", "")))
        _apply_invoice_fields(snapshot, raw, now)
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


async def _link_invoices_to_quotes(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    raw_quotes: list[dict[str, Any]],
) -> None:
    """Propage la liaison devis→facture du côté facture.

    Qonto ne renvoie pas l'id du devis sur l'objet facture : la seule source
    est `invoice_ids` côté devis. On inverse ici en mettant à jour
    `InvoiceSnapshot.qonto_quote_id` pour chaque facture mentionnée.
    """
    mapping: dict[str, str] = {}
    for raw in raw_quotes:
        quote_id = str(raw.get("id", "")) or None
        if not quote_id:
            continue
        for invoice_id in _invoice_ids_from_quote_raw(raw):
            mapping[invoice_id] = quote_id

    if not mapping:
        return

    for invoice_qonto_id, quote_qonto_id in mapping.items():
        await db.execute(
            update(InvoiceSnapshot)
            .where(
                InvoiceSnapshot.tenant_id == tenant_uuid,
                InvoiceSnapshot.qonto_id == invoice_qonto_id,
            )
            .values(qonto_quote_id=quote_qonto_id)
        )
    await db.commit()


async def sync_quotes(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> int | None:
    """Resync les devis du tenant. Retourne le nombre de devis synchronisés,
    ou None en cas d'erreur de communication avec le proxy.

    Sert au calcul du taux de conversion (devis envoyés → factures issues) et
    à la liaison N° devis sur les factures (Qonto ne la renvoie qu'ici).
    """
    raw_quotes = await _fetch_pages(tenant_id, "/quotes", "quotes")
    if raw_quotes is None:
        return None

    if raw_quotes:
        logger.info(
            "dashboard sync_quotes tenant=%s sample keys=%s",
            tenant_id,
            sorted(raw_quotes[0].keys()),
        )

    await db.execute(delete(QuoteSnapshot).where(QuoteSnapshot.tenant_id == tenant_uuid))

    now = datetime.now(UTC)
    for raw in raw_quotes:
        snapshot = QuoteSnapshot(tenant_id=tenant_uuid, qonto_id=str(raw.get("id", "")))
        _apply_quote_fields(snapshot, raw, now)
        db.add(snapshot)

    await db.commit()

    await _link_invoices_to_quotes(db, tenant_uuid, raw_quotes)
    return len(raw_quotes)


async def sync_one_invoice(
    tenant_id: str,
    invoice_qonto_id: str,
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
) -> bool:
    """Récupère 1 facture chez Qonto (`GET /client_invoices/{id}`) et upsert le snapshot.

    Retourne True si l'opération a abouti (y compris si la facture a été
    supprimée — on retire alors le snapshot). False sinon.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint=f"/client_invoices/{invoice_qonto_id}",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        if _is_qonto_not_found(response.error):
            await db.execute(
                delete(InvoiceSnapshot).where(
                    InvoiceSnapshot.tenant_id == tenant_uuid,
                    InvoiceSnapshot.qonto_id == invoice_qonto_id,
                )
            )
            await db.commit()
            return True
        logger.warning(
            "dashboard sync_one_invoice: error tenant=%s invoice=%s: %s",
            tenant_id,
            invoice_qonto_id,
            response.error,
        )
        return False

    raw = (response.data or {}).get("client_invoice") or response.data or {}
    if not raw or not raw.get("id"):
        return False

    qonto_id = str(raw["id"])
    existing = (
        await db.execute(
            select(InvoiceSnapshot).where(
                InvoiceSnapshot.tenant_id == tenant_uuid,
                InvoiceSnapshot.qonto_id == qonto_id,
            )
        )
    ).scalar_one_or_none()

    if existing is None:
        existing = InvoiceSnapshot(tenant_id=tenant_uuid, qonto_id=qonto_id)
        db.add(existing)
    _apply_invoice_fields(existing, raw, datetime.now(UTC))
    await db.commit()
    return True


async def sync_one_quote(
    tenant_id: str,
    quote_qonto_id: str,
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
) -> bool:
    """Récupère 1 devis chez Qonto (`GET /quotes/{id}`) et upsert le snapshot."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint=f"/quotes/{quote_qonto_id}",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        if _is_qonto_not_found(response.error):
            await db.execute(
                delete(QuoteSnapshot).where(
                    QuoteSnapshot.tenant_id == tenant_uuid,
                    QuoteSnapshot.qonto_id == quote_qonto_id,
                )
            )
            await db.commit()
            return True
        logger.warning(
            "dashboard sync_one_quote: error tenant=%s quote=%s: %s",
            tenant_id,
            quote_qonto_id,
            response.error,
        )
        return False

    raw = (response.data or {}).get("quote") or response.data or {}
    if not raw or not raw.get("id"):
        return False

    qonto_id = str(raw["id"])
    existing = (
        await db.execute(
            select(QuoteSnapshot).where(
                QuoteSnapshot.tenant_id == tenant_uuid,
                QuoteSnapshot.qonto_id == qonto_id,
            )
        )
    ).scalar_one_or_none()

    if existing is None:
        existing = QuoteSnapshot(tenant_id=tenant_uuid, qonto_id=qonto_id)
        db.add(existing)
    _apply_quote_fields(existing, raw, datetime.now(UTC))
    await db.commit()

    await _link_invoices_to_quotes(db, tenant_uuid, [raw])
    return True


def fire_and_forget_sync_invoice(tenant_id: str, invoice_qonto_id: str | None) -> None:
    """Lance un sync_one_invoice en tâche de fond. À appeler depuis les agent
    tools après une action qui modifie une facture, en fire-and-forget.

    Les erreurs sont loguées mais ne remontent jamais à l'appelant — c'est un
    « best effort », le cron 6h rattrapera si ça échoue.
    """
    if not invoice_qonto_id:
        return

    async def _run() -> None:
        try:
            tenant_uuid = uuid.UUID(tenant_id)
        except (ValueError, AttributeError):
            logger.warning("fire_and_forget_sync_invoice: invalid tenant_id=%s", tenant_id)
            return
        try:
            async with async_session_factory() as session:
                await sync_one_invoice(tenant_id, invoice_qonto_id, session, tenant_uuid)
        except Exception:
            logger.exception(
                "fire_and_forget_sync_invoice failed tenant=%s invoice=%s",
                tenant_id,
                invoice_qonto_id,
            )

    asyncio.create_task(_run())


def fire_and_forget_sync_quote(tenant_id: str, quote_qonto_id: str | None) -> None:
    """Idem pour les devis."""
    if not quote_qonto_id:
        return

    async def _run() -> None:
        try:
            tenant_uuid = uuid.UUID(tenant_id)
        except (ValueError, AttributeError):
            logger.warning("fire_and_forget_sync_quote: invalid tenant_id=%s", tenant_id)
            return
        try:
            async with async_session_factory() as session:
                await sync_one_quote(tenant_id, quote_qonto_id, session, tenant_uuid)
        except Exception:
            logger.exception(
                "fire_and_forget_sync_quote failed tenant=%s quote=%s",
                tenant_id,
                quote_qonto_id,
            )

    asyncio.create_task(_run())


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
