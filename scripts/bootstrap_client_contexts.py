"""One-shot bootstrap: populate ClientContext for all active tenants.

Usage: python -m scripts.bootstrap_client_contexts
"""

import asyncio
import json
import logging
import uuid

from sqlalchemy import select

from src.db import async_session_factory
from src.models.client_context import ClientContext
from src.models.subscription import Subscription
from src.models.tenant import Tenant
from src.websocket.protocol import WSCommand, WSResponse
from src.websocket.server import ws_manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def _ws_call(tenant_id: str, method: str, endpoint: str, **kwargs) -> WSResponse:
    command = WSCommand(
        id=str(uuid.uuid4()),
        method=method,
        endpoint=endpoint,
        query=kwargs.get("query"),
        body=kwargs.get("body"),
    )
    return await ws_manager.send_command(tenant_id, command)


async def _fetch_clients(tenant_id: str) -> list[dict]:
    response = await _ws_call(tenant_id, "GET", "/clients", query={"per_page": "100"})
    if response.error:
        raise ConnectionError(response.error)
    data = response.data
    if isinstance(data, dict):
        return data.get("clients", [])
    return data if isinstance(data, list) else []


async def _fetch_quotes_for_client(tenant_id: str, client_id: str) -> list[dict]:
    response = await _ws_call(
        tenant_id, "GET", "/quotes", query={"client_id": client_id, "per_page": "100"}
    )
    if response.error:
        return []
    data = response.data
    if isinstance(data, dict):
        return data.get("quotes", [])
    return data if isinstance(data, list) else []


async def _fetch_invoices_for_client(tenant_id: str, client_id: str) -> list[dict]:
    response = await _ws_call(
        tenant_id, "GET", "/invoices", query={"client_id": client_id, "per_page": "100"}
    )
    if response.error:
        return []
    data = response.data
    if isinstance(data, dict):
        return data.get("invoices", [])
    return data if isinstance(data, list) else []


async def _bootstrap_tenant(tenant: Tenant, tenant_id_str: str) -> int:
    clients = await _fetch_clients(tenant_id_str)
    bootstrapped = 0

    for client in clients:
        client_id = client.get("id")
        if not client_id:
            continue

        try:
            quotes = await _fetch_quotes_for_client(tenant_id_str, str(client_id))
            invoices = await _fetch_invoices_for_client(tenant_id_str, str(client_id))
        except Exception:
            logger.warning("Failed to fetch data for client %s, skipping", client_id)
            continue

        context = {
            "client": client,
            "quotes": quotes,
            "invoices": invoices,
        }

        async with async_session_factory() as session:
            existing = await session.execute(
                select(ClientContext).where(
                    ClientContext.tenant_id == tenant.id,
                    ClientContext.client_id == str(client_id),
                )
            )
            if existing.scalar_one_or_none() is not None:
                continue

            session.add(
                ClientContext(
                    tenant_id=tenant.id,
                    client_id=str(client_id),
                    context_json=context,
                )
            )
            await session.commit()
            bootstrapped += 1

    return bootstrapped


async def main() -> None:
    logger.info("Starting client context bootstrap")

    async with async_session_factory() as session:
        result = await session.execute(
            select(Tenant)
            .join(Subscription, Subscription.tenant_id == Tenant.id)
            .where(Subscription.status == "active")
        )
        tenants = list(result.scalars().all())

    logger.info("Found %d active tenants", len(tenants))

    for tenant in tenants:
        tenant_id_str = str(tenant.id)
        try:
            count = await _bootstrap_tenant(tenant, tenant_id_str)
            logger.info("Processing tenant %s... %d clients bootstrapped", tenant.name, count)
        except ConnectionError:
            logger.warning("Proxy not connected for tenant %s, skipping", tenant.name)
        except Exception:
            logger.warning("Unexpected error for tenant %s, skipping", tenant.name, exc_info=True)

    logger.info("Bootstrap complete")


if __name__ == "__main__":
    asyncio.run(main())
