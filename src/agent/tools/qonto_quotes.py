"""Agent tools for Qonto quote lifecycle management via WebSocket proxy."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.sync import fire_and_forget_sync_invoice, fire_and_forget_sync_quote
from src.models.client_context import ClientContext
from src.websocket.protocol import WSCommand
from src.websocket.server import ws_manager

logger = logging.getLogger(__name__)


def _extract_quote_id(response_data: dict | None) -> str | None:
    """Extrait l'ID du devis depuis le payload renvoyé par Qonto."""
    if not response_data:
        return None
    quote = response_data.get("quote") if isinstance(response_data, dict) else None
    if isinstance(quote, dict):
        quote_id = quote.get("id")
        if quote_id:
            return str(quote_id)
    return None


def _extract_invoice_id_from_quote_validation(response_data: dict | None) -> str | None:
    """qonto_validate_quote renvoie {'invoice': {'client_invoice': {...}}} ou variantes."""
    if not response_data:
        return None
    invoice_payload = response_data.get("invoice") if isinstance(response_data, dict) else None
    if isinstance(invoice_payload, dict):
        nested = invoice_payload.get("client_invoice")
        if isinstance(nested, dict) and nested.get("id"):
            return str(nested["id"])
        if invoice_payload.get("id"):
            return str(invoice_payload["id"])
    return None


_DEDUP_WINDOW = timedelta(minutes=10)


async def _check_duplicate_quote(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    client_id: str,
) -> dict | None:
    """Return a duplicate-suspected error if a quote for the same client was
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

    quotes = (row.context_json or {}).get("quotes") or []
    if not quotes:
        return None

    last = quotes[-1]
    return {
        "error": "duplicate_suspected",
        "existing_id": last.get("id"),
        "existing_number": last.get("number"),
        "hint": (
            "Un devis pour ce client a été créé/modifié dans les 10 dernières minutes. "
            "Si l'utilisateur confirme un envoi, utilise qonto_send_quote sur ce devis existant. "
            "S'il veut vraiment un nouveau devis, demande-lui une confirmation explicite avant "
            "de réessayer qonto_create_quote."
        ),
    }


async def qonto_create_quote(
    tenant_id: str,
    quote_data: dict,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
) -> dict:
    """Create a new quote. Write operation — requires user confirmation.

    quote_data should contain: client_id, issue_date, expiry_date, currency, items
    Items format: [{title, quantity, unit_price: {value, currency}, vat_rate, description?, discount?}]
    Amounts must be strings ("800.00"). VAT as decimal fraction string ("0.085" = 8.5%).
    Don't send 'number' — Qonto auto-generates it.

    Backend dedup: if a quote for the same client was created in the last 10 minutes,
    this function returns {"error": "duplicate_suspected", ...} instead of creating a duplicate.
    """
    if db is not None and tenant_uuid is not None:
        client_id = quote_data.get("client_id")
        if client_id:
            dup = await _check_duplicate_quote(db, tenant_uuid, str(client_id))
            if dup is not None:
                logger.info(
                    "qonto_create_quote: duplicate suspected for tenant=%s client=%s existing=%s",
                    tenant_id,
                    client_id,
                    dup.get("existing_number") or dup.get("existing_id"),
                )
                return dup

    command = WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/quotes", body=quote_data)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_quote(tenant_id, _extract_quote_id(response.data))
    return response.data


async def qonto_update_quote(tenant_id: str, quote_id: str, update_data: dict) -> dict:
    """Update a draft quote. Only works on draft/pending_approval status.
    Refuses modification of sent quotes."""
    command = WSCommand(id=str(uuid.uuid4()), method="PATCH", endpoint=f"/quotes/{quote_id}", body=update_data)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_quote(tenant_id, quote_id)
    return response.data


async def qonto_send_quote(tenant_id: str, quote_id: str, send_data: dict) -> dict:
    """Send a quote by email via Qonto infrastructure.

    send_data:
      - send_to: [email]            (required, non-empty array)
      - copy_to_self: bool          (optional, default True)
      - email_title: str            (optional — Qonto template used if absent)
      - email_body: str             (optional — Qonto template used if absent)

    The agent must NEVER ask the user for email_title; if it wants to
    personalize, it generates 'Devis <number> – <client>' from quote data.
    Write operation — requires user confirmation."""
    command = WSCommand(id=str(uuid.uuid4()), method="POST", endpoint=f"/quotes/{quote_id}/send", body=send_data)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_quote(tenant_id, quote_id)
    return response.data


async def qonto_validate_quote(tenant_id: str, quote_id: str) -> dict:
    """Validate a quote → creates a draft invoice from quote items.
    Write operation — requires user confirmation."""
    # First, get the quote details
    get_command = WSCommand(id=str(uuid.uuid4()), method="GET", endpoint=f"/quotes/{quote_id}")
    quote_response = await ws_manager.send_command(tenant_id, get_command)
    if quote_response.error:
        return {"error": quote_response.error}

    quote = quote_response.data
    if isinstance(quote, dict) and "quote" in quote:
        quote = quote["quote"]

    # Create draft invoice from quote items
    invoice_data = {
        "client_id": quote.get("client_id"),
        "issue_date": quote.get("issue_date"),
        "due_date": quote.get("expiry_date"),
        "currency": quote.get("currency", "EUR"),
        "items": quote.get("items", []),
        "status": "draft",
    }
    if quote.get("discount"):
        invoice_data["discount"] = quote["discount"]

    create_command = WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/invoices", body=invoice_data)
    invoice_response = await ws_manager.send_command(tenant_id, create_command)
    if invoice_response.error:
        return {"error": invoice_response.error}

    result = {
        "validated": True,
        "quote_id": quote_id,
        "invoice": invoice_response.data,
    }
    # Le devis change de statut (validated/converted) et une nouvelle facture est créée :
    # on synchronise les deux pour que le dashboard reflète l'état immédiatement.
    fire_and_forget_sync_quote(tenant_id, quote_id)
    fire_and_forget_sync_invoice(tenant_id, _extract_invoice_id_from_quote_validation(result))
    return result


async def qonto_list_quotes(tenant_id: str, **filters) -> dict:
    """List quotes. Read-only — no confirmation needed."""
    query = {k: str(v) for k, v in filters.items() if v is not None}
    query.setdefault("per_page", "100")
    command = WSCommand(id=str(uuid.uuid4()), method="GET", endpoint="/quotes", query=query)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data


async def qonto_get_quote(tenant_id: str, quote_id: str) -> dict:
    """Get a single quote by ID. Read-only."""
    command = WSCommand(id=str(uuid.uuid4()), method="GET", endpoint=f"/quotes/{quote_id}")
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data
