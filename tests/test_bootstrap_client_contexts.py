"""Tests for the bootstrap_client_contexts script."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from src.models.client_context import ClientContext
from src.models.subscription import Subscription
from src.models.tenant import Tenant
from src.websocket.protocol import WSResponse


def _make_tenant(name="ACME Corp"):
    t = Tenant(id=uuid.uuid4(), name=name)
    return t


def _make_subscription(tenant_id, status="active"):
    return Subscription(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        stripe_customer_id="cus_test",
        stripe_subscription_id="sub_test",
        plan="solo",
        status=status,
        actions_used=0,
        actions_limit=50,
    )


def _clients_response(*names):
    clients = [{"id": f"cli-{i}", "name": n} for i, n in enumerate(names)]
    return WSResponse(id="r", status=200, data={"clients": clients})


def _quotes_response():
    return WSResponse(id="r", status=200, data={"quotes": [{"id": "q1"}]})


def _invoices_response():
    return WSResponse(id="r", status=200, data={"invoices": [{"id": "inv1"}]})


def _error_response(msg="Proxy not connected"):
    return WSResponse(id="r", status=503, error=msg)


@pytest.mark.asyncio
async def test_bootstrap_creates_client_contexts(db_session):
    tenant = _make_tenant()
    sub = _make_subscription(tenant.id)
    db_session.add_all([tenant, sub])
    await db_session.commit()

    async def fake_send(tid, cmd):
        if cmd.endpoint == "/clients":
            return _clients_response("Alpha")
        if cmd.endpoint == "/quotes":
            return _quotes_response()
        if cmd.endpoint == "/invoices":
            return _invoices_response()
        return _error_response("unknown endpoint")

    with (
        patch("scripts.bootstrap_client_contexts.async_session_factory") as mock_factory,
        patch("scripts.bootstrap_client_contexts.ws_manager") as mock_ws,
    ):
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=db_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_ws.send_command = AsyncMock(side_effect=fake_send)

        from scripts.bootstrap_client_contexts import main

        await main()

    from sqlalchemy import select

    result = await db_session.execute(select(ClientContext))
    contexts = result.scalars().all()
    assert len(contexts) == 1
    assert contexts[0].client_id == "cli-0"
    assert contexts[0].tenant_id == tenant.id


@pytest.mark.asyncio
async def test_bootstrap_skips_existing_contexts(db_session):
    tenant = _make_tenant()
    sub = _make_subscription(tenant.id)
    existing = ClientContext(
        tenant_id=tenant.id,
        client_id="cli-0",
        context_json={"client": {}},
    )
    db_session.add_all([tenant, sub, existing])
    await db_session.commit()

    async def fake_send(tid, cmd):
        if cmd.endpoint == "/clients":
            return _clients_response("Alpha")
        if cmd.endpoint == "/quotes":
            return _quotes_response()
        if cmd.endpoint == "/invoices":
            return _invoices_response()
        return _error_response("unknown endpoint")

    with (
        patch("scripts.bootstrap_client_contexts.async_session_factory") as mock_factory,
        patch("scripts.bootstrap_client_contexts.ws_manager") as mock_ws,
    ):
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=db_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_ws.send_command = AsyncMock(side_effect=fake_send)

        from scripts.bootstrap_client_contexts import main

        await main()

    from sqlalchemy import func, select

    result = await db_session.execute(select(func.count()).select_from(ClientContext))
    assert result.scalar() == 1


@pytest.mark.asyncio
async def test_bootstrap_skips_tenant_when_proxy_down(db_session):
    tenant = _make_tenant()
    sub = _make_subscription(tenant.id)
    db_session.add_all([tenant, sub])
    await db_session.commit()

    with (
        patch("scripts.bootstrap_client_contexts.async_session_factory") as mock_factory,
        patch("scripts.bootstrap_client_contexts.ws_manager") as mock_ws,
    ):
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=db_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_ws.send_command = AsyncMock(return_value=_error_response())

        from scripts.bootstrap_client_contexts import main

        await main()

    from sqlalchemy import select

    result = await db_session.execute(select(ClientContext))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_bootstrap_skips_inactive_tenants(db_session):
    active_tenant = _make_tenant("Active Corp")
    inactive_tenant = _make_tenant("Inactive Corp")
    db_session.add_all(
        [
            active_tenant,
            inactive_tenant,
            _make_subscription(active_tenant.id, "active"),
            _make_subscription(inactive_tenant.id, "canceled"),
        ]
    )
    await db_session.commit()

    async def fake_send(tid, cmd):
        if cmd.endpoint == "/clients":
            return _clients_response("Client A")
        if cmd.endpoint == "/quotes":
            return _quotes_response()
        if cmd.endpoint == "/invoices":
            return _invoices_response()
        return _error_response("unknown endpoint")

    with (
        patch("scripts.bootstrap_client_contexts.async_session_factory") as mock_factory,
        patch("scripts.bootstrap_client_contexts.ws_manager") as mock_ws,
    ):
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=db_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_ws.send_command = AsyncMock(side_effect=fake_send)

        from scripts.bootstrap_client_contexts import main

        await main()

    from sqlalchemy import select

    result = await db_session.execute(select(ClientContext))
    contexts = result.scalars().all()
    assert len(contexts) == 1
    assert contexts[0].tenant_id == active_tenant.id
