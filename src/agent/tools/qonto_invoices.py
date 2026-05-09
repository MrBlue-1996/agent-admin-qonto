"""Agent tools for the full invoice lifecycle via WebSocket proxy."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.sync import fire_and_forget_sync_invoice
from src.models.client_context import ClientContext
from src.websocket.protocol import WSCommand
from src.websocket.server import ws_manager

logger = logging.getLogger(__name__)


def _extract_invoice_id(response_data: dict | None) -> str | None:
    """Extrait l'ID de la facture depuis le payload renvoyé par Qonto.
    Qonto wrappe la facture dans `client_invoice` pour les créations/mises à jour.
    """
    if not response_data:
        return None
    invoice = response_data.get("client_invoice") if isinstance(response_data, dict) else None
    if isinstance(invoice, dict):
        invoice_id = invoice.get("id")
        if invoice_id:
            return str(invoice_id)
    return None


_DEDUP_WINDOW = timedelta(minutes=10)


async def _check_duplicate_invoice(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    client_id: str,
) -> dict | None:
    """Return a duplicate-suspected error if an invoice for the same client was
    created/updated within the dedup window. Otherwise return None.
    """
    stmt = select(ClientContext).where(
        ClientContext.tenant_id == tenant_uuid,
        ClientContext.client_id == client_id,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None or row.updated_at is None:
        return None

    age = datetime.now(UTC) - row.updated_at
    if age >= _DEDUP_WINDOW:
        return None

    invoices = (row.context_json or {}).get("invoices") or []
    if not invoices:
        return None

    last = invoices[-1]
    return {
        "error": "duplicate_suspected",
        "existing_id": last.get("id"),
        "existing_number": last.get("number"),
        "hint": (
            "Une facture pour ce client a été créée/modifiée dans les 10 dernières minutes. "
            "Si l'utilisateur veut la finaliser ou l'envoyer, utilise qonto_finalize_invoice "
            "ou qonto_send_invoice sur cette facture existante. S'il veut vraiment une nouvelle "
            "facture, demande-lui une confirmation explicite avant de réessayer qonto_create_invoice."
        ),
    }


async def qonto_create_invoice(
    tenant_id: str,
    invoice_data: dict,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
) -> dict:
    """Create a new draft invoice. Write operation — requires confirmation.

    invoice_data: client_id, issue_date, due_date, currency, payment_methods [{iban}], items
    Items: [{title, quantity, unit_price: {value, currency}, vat_rate}]
    Amounts as strings. VAT as decimal string ("0.20" = 20%).
    Status defaults to "draft".

    Backend dedup: if an invoice for the same client was created in the last 10 minutes,
    this function returns {"error": "duplicate_suspected", ...} instead of creating a duplicate.
    """
    if db is not None and tenant_uuid is not None:
        client_id = invoice_data.get("client_id")
        if client_id:
            dup = await _check_duplicate_invoice(db, tenant_uuid, str(client_id))
            if dup is not None:
                logger.info(
                    "qonto_create_invoice: duplicate suspected for tenant=%s client=%s existing=%s",
                    tenant_id,
                    client_id,
                    dup.get("existing_number") or dup.get("existing_id"),
                )
                return dup

    invoice_data.setdefault("status", "draft")
    command = WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/invoices", body=invoice_data)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, _extract_invoice_id(response.data))
    return response.data


async def qonto_update_invoice(tenant_id: str, invoice_id: str, update_data: dict) -> dict:
    """Update a draft invoice. Only works on draft status.

    Refuses modification of finalized invoices.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="PUT",
        endpoint=f"/invoices/{invoice_id}",
        body=update_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_finalize_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Finalize a draft invoice. IRREVERSIBLE — once finalized, cannot be modified.

    Write operation — requires explicit confirmation with warning.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/finalize",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_send_invoice(tenant_id: str, invoice_id: str, send_data: dict) -> dict:
    """Send an invoice by email via Qonto.

    send_data:
      - send_to: [email]            (required, non-empty array)
      - copy_to_self: bool          (optional, default True)
      - email_title: str            (optional — Qonto template used if absent)
      - email_body: str             (optional — Qonto template used if absent)

    The agent must NEVER ask the user for email_title; if it wants to
    personalize, it generates 'Facture <number> – <client>' from invoice data.
    Write operation — requires confirmation.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/send",
        body=send_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_get_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Get a single invoice. Read-only."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint=f"/invoices/{invoice_id}",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data


async def qonto_mark_invoice_paid(tenant_id: str, invoice_id: str) -> dict:
    """Mark an invoice as paid. Write operation — requires confirmation."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/mark_paid",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_cancel_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Cancel a finalized invoice. IRREVERSIBLE — generates a credit note.

    Only works on finalized invoices. Draft invoices cannot be cancelled.
    Write operation — requires explicit confirmation with warning.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/cancel",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data
