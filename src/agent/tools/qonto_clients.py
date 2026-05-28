"""Agent tools for Qonto client management via WebSocket proxy."""

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.tools._projections import _INVOICE_LIST_FIELDS, _QUOTE_LIST_FIELDS, _project_item
from src.agent.tools.company_search import search_company
from src.models.client_context import ClientContext
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)

_PUBLIC_REGISTRY_MAX_RESULTS = 3


async def _fetch_client_quotes(tenant_id: str, client_id: str) -> list[dict]:
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint="/quotes",
        query={"client_id": client_id, "per_page": "100"},
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return []
    data = response.data or {}
    return data.get("quotes", []) if isinstance(data, dict) else []


async def _fetch_client_invoices(tenant_id: str, client_id: str) -> list[dict]:
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint="/invoices",
        query={"client_id": client_id, "per_page": "100"},
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return []
    data = response.data or {}
    return data.get("client_invoices", []) if isinstance(data, dict) else []


async def _bootstrap_client_context(
    db: AsyncSession,
    tenant_id: str,
    tenant_uuid: uuid.UUID,
    client_id: str,
    client_name: str | None,
) -> dict[str, Any]:
    quotes = await _fetch_client_quotes(tenant_id, client_id)
    invoices = await _fetch_client_invoices(tenant_id, client_id)
    context = {
        "quotes": [_project_item(q, _QUOTE_LIST_FIELDS) for q in quotes if isinstance(q, dict)],
        "invoices": [_project_item(inv, _INVOICE_LIST_FIELDS) for inv in invoices if isinstance(inv, dict)],
    }

    record = ClientContext(
        tenant_id=tenant_uuid,
        client_id=client_id,
        client_name=client_name,
        context_json=context,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return context


async def _enrich_from_public_registry(
    tenant_id: str,
    client: dict,
    public_company: dict,
    db: AsyncSession | None,
    tenant_uuid: uuid.UUID | None,
) -> dict[str, Any]:
    """Auto-fill missing Qonto client fields from public registry data.

    Updates the Qonto client via API and saves dirigeants in client_context.
    Returns dict of fields that were auto-filled.
    """
    client_id = client.get("id")
    if not client_id:
        return {}

    update_data: dict[str, Any] = {}
    if not client.get("address") and public_company.get("adresse"):
        update_data["address"] = public_company["adresse"]
    if not client.get("vat_number") and public_company.get("tva_intracommunautaire"):
        update_data["vat_number"] = public_company["tva_intracommunautaire"]

    if update_data:
        await qonto_client_update(tenant_id, client_id, update_data)

    # Save dirigeants in local client_context
    dirigeants = public_company.get("dirigeants", [])
    if db and tenant_uuid and dirigeants:
        stmt = select(ClientContext).where(
            ClientContext.tenant_id == tenant_uuid,
            ClientContext.client_id == client_id,
        )
        row = (await db.execute(stmt)).scalar_one_or_none()
        if row:
            ctx = dict(row.context_json) if row.context_json else {}
            ctx["dirigeants"] = dirigeants
            row.context_json = ctx
            await db.commit()

    return update_data


async def qonto_client_find(
    tenant_id: str,
    name: str,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
) -> dict:
    """Search Qonto clients by name and enrich from public registry.

    Also searches the French public company registry. When a client exists
    in Qonto with missing fields, auto-fills address and VAT from public data.
    Saves directors info in local client_context.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint="/clients",
        query={"search": name},
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}

    result = response.data

    # Search public registry in parallel
    try:
        public = await search_company(name)
    except Exception:
        logger.warning("Public registry search failed for %s", name, exc_info=True)
        public = {"results": []}
    public_results = public.get("results", [])

    clients = result.get("clients", []) if isinstance(result, dict) else []

    if not clients:
        # Client not in Qonto — return public registry results
        if public_results:
            result["public_registry"] = public_results[:_PUBLIC_REGISTRY_MAX_RESULTS]
        return result

    client = clients[0]

    # Auto-enrich Qonto client with missing public data
    if public_results:
        enriched = await _enrich_from_public_registry(
            tenant_id,
            client,
            public_results[0],
            db,
            tenant_uuid,
        )
        if enriched:
            result["auto_enriched"] = enriched
        result["public_registry"] = public_results[:_PUBLIC_REGISTRY_MAX_RESULTS]

    if db is None or tenant_uuid is None:
        return result

    client_id = client.get("id")
    if not client_id:
        return result

    stmt = select(ClientContext).where(
        ClientContext.tenant_id == tenant_uuid,
        ClientContext.client_id == client_id,
    )
    existing = (await db.execute(stmt)).scalar_one_or_none()

    if existing:
        context = existing.context_json or {}
    else:
        context = await _bootstrap_client_context(
            db,
            tenant_id,
            tenant_uuid,
            client_id,
            client.get("name"),
        )

    result["client_context"] = context
    return result


async def qonto_client_create(tenant_id: str, client_data: dict) -> dict:
    """Create a new Qonto client. Requires confirmation from user.

    `currency` (EUR) et `locale` (fr) sont posés par défaut s'ils manquent : Qonto
    les exige sur le client pour pouvoir créer une facture (la facture en hérite).
    Sans eux, la facturation échoue avec une erreur `currency`/`locale` required.
    """
    client_data.setdefault("currency", "EUR")
    client_data.setdefault("locale", "fr")
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint="/clients",
        body=client_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data


async def qonto_client_update(tenant_id: str, client_id: str, update_data: dict) -> dict:
    """Update an existing Qonto client. Write operation — requires confirmation."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="PATCH",
        endpoint=f"/clients/{client_id}",
        body=update_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data
