"""Agent tools for Qonto quote lifecycle management via WebSocket proxy."""

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.tools._library_resolver import resolve_items_to_library
from src.agent.tools._projections import project_quote_list
from src.dashboard.sync import fire_and_forget_sync_invoice, fire_and_forget_sync_quote
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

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
    Don't send 'number' — Qonto auto-generates it and returns it in the response.

    Avant le POST, chaque item sans `product_id` est automatiquement attaché
    à un article de la bibliothèque Qonto (match textuel exact, sinon
    matching sémantique via Haiku, sinon création d'un nouvel article via
    find-or-create). L'agent n'a rien à faire de spécial.
    """
    _ = db, tenant_uuid  # gardés dans la signature pour le dispatcher

    if isinstance(quote_data.get("items"), list):
        try:
            await resolve_items_to_library(tenant_id, quote_data["items"])
        except Exception:
            logger.exception(
                "library resolver failed for tenant=%s — quote will be POSTed as-is",
                tenant_id,
            )

    command = WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/quotes", body=quote_data)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_quote(tenant_id, _extract_quote_id(response.data))
    return response.data


async def qonto_update_quote(tenant_id: str, quote_id: str, update_data: dict) -> dict:
    """Update a draft quote. Only works on draft/pending_approval status.
    Refuses modification of sent quotes.

    Si `update_data` contient des `items`, ceux-ci sont passés au resolver
    (mêmes garanties que `qonto_create_quote`).
    """
    if isinstance(update_data.get("items"), list):
        try:
            await resolve_items_to_library(tenant_id, update_data["items"])
        except Exception:
            logger.exception(
                "library resolver failed for tenant=%s quote_id=%s — patch will go as-is",
                tenant_id,
                quote_id,
            )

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
    query.setdefault("per_page", "25")
    command = WSCommand(id=str(uuid.uuid4()), method="GET", endpoint="/quotes", query=query)
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return project_quote_list(response.data)


async def qonto_get_quote(tenant_id: str, quote_id: str) -> dict:
    """Get a single quote by ID. Read-only."""
    command = WSCommand(id=str(uuid.uuid4()), method="GET", endpoint=f"/quotes/{quote_id}")
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data
