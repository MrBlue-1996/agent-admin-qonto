"""Agent tools for Qonto client management via WebSocket proxy."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.client_context import ClientContext
from src.websocket.protocol import WSCommand
from src.websocket.server import ws_manager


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
    return data.get("invoices", []) if isinstance(data, dict) else []


async def _bootstrap_client_context(
    db: AsyncSession,
    tenant_id: str,
    tenant_uuid: uuid.UUID,
    client_id: str,
    client_name: str | None,
) -> dict[str, Any]:
    quotes = await _fetch_client_quotes(tenant_id, client_id)
    invoices = await _fetch_client_invoices(tenant_id, client_id)
    context = {"quotes": quotes, "invoices": invoices}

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


async def qonto_client_find(
    tenant_id: str,
    name: str,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
) -> dict:
    """Search Qonto clients by name.

    When db and tenant_uuid are provided, bootstraps a client_context record
    on first lookup so subsequent calls return cached quotes/invoices.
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
    if db is None or tenant_uuid is None:
        return result

    clients = result.get("clients", []) if isinstance(result, dict) else []
    if not clients:
        return result

    client = clients[0]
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
    """Create a new Qonto client. Requires confirmation from user."""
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
