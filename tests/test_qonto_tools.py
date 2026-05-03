"""Tests for Qonto client and product agent tools."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.websocket.protocol import WSResponse


@pytest.mark.asyncio
async def test_client_find_sends_correct_command():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"clients": [{"name": "ACME"}]})
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "GET"
        assert command.endpoint == "/clients"
        assert command.query == {"search": "ACME"}
        assert result == {"clients": [{"name": "ACME"}]}


@pytest.mark.asyncio
async def test_client_create_sends_post():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=200, data={"id": "new-client-id"}))
        from src.agent.tools.qonto_clients import qonto_client_create

        result = await qonto_client_create("tenant-1", {"name": "New Corp", "kind": "company"})

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "POST"
        assert command.endpoint == "/clients"
        assert command.body == {"name": "New Corp", "kind": "company"}
        assert result == {"id": "new-client-id"}


@pytest.mark.asyncio
async def test_client_find_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_client_create_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_create

        result = await qonto_client_create("tenant-1", {"name": "Fail Corp"})
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_client_find_bootstraps_context_on_first_call():
    tenant_uuid = uuid.uuid4()
    client_id = "cli_123"

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:

        async def route_command(_tenant_id, cmd):
            if cmd.endpoint == "/clients":
                return WSResponse(
                    id=cmd.id,
                    status=200,
                    data={"clients": [{"id": client_id, "name": "ACME Corp"}]},
                )
            if cmd.endpoint == "/quotes":
                return WSResponse(
                    id=cmd.id,
                    status=200,
                    data={"quotes": [{"id": "q1", "amount": "1000.00"}]},
                )
            if cmd.endpoint == "/invoices":
                return WSResponse(
                    id=cmd.id,
                    status=200,
                    data={"invoices": [{"id": "inv1", "amount": "500.00"}]},
                )
            return WSResponse(id=cmd.id, status=404, error="Not found")

        mock_ws.send_command = AsyncMock(side_effect=route_command)

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME", db=mock_db, tenant_uuid=tenant_uuid)

    assert result["clients"] == [{"id": client_id, "name": "ACME Corp"}]
    assert result["client_context"]["quotes"] == [{"id": "q1", "amount": "1000.00"}]
    assert result["client_context"]["invoices"] == [{"id": "inv1", "amount": "500.00"}]
    mock_db.add.assert_called_once()
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_client_find_returns_existing_context():
    tenant_uuid = uuid.uuid4()
    client_id = "cli_456"
    cached_context = {"quotes": [{"id": "q_old"}], "invoices": []}

    existing_record = MagicMock()
    existing_record.context_json = cached_context

    mock_db = AsyncMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = existing_record
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={"clients": [{"id": client_id, "name": "Old Corp"}]},
            )
        )

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "Old Corp", db=mock_db, tenant_uuid=tenant_uuid)

    assert result["client_context"] == cached_context
    mock_db.add.assert_not_called()
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_client_find_no_bootstrap_without_db():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={"clients": [{"id": "cli_789", "name": "NoDB Corp"}]},
            )
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "NoDB Corp")

    assert "client_context" not in result
    assert result == {"clients": [{"id": "cli_789", "name": "NoDB Corp"}]}


@pytest.mark.asyncio
async def test_client_find_no_clients_returns_result_without_context():
    mock_db = AsyncMock()
    tenant_uuid = uuid.uuid4()

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"clients": []})
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "Ghost", db=mock_db, tenant_uuid=tenant_uuid)

    assert result == {"clients": []}
    assert "client_context" not in result
    mock_db.add.assert_not_called()


@pytest.mark.asyncio
async def test_client_find_error_skips_bootstrap():
    mock_db = AsyncMock()
    tenant_uuid = uuid.uuid4()

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=503, error="Proxy not connected")
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME", db=mock_db, tenant_uuid=tenant_uuid)

    assert result == {"error": "Proxy not connected"}
    mock_db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_product_find_sends_correct_command():
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"products": [{"name": "Widget"}]})
        )
        from src.agent.tools.qonto_products import qonto_product_find

        result = await qonto_product_find("tenant-1", "Widget")

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "GET"
        assert command.endpoint == "/products"
        assert command.query == {"search": "Widget"}
        assert result == {"products": [{"name": "Widget"}]}


@pytest.mark.asyncio
async def test_product_find_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_products import qonto_product_find

        result = await qonto_product_find("tenant-1", "Widget")
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_product_create_sends_post():
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=200, data={"id": "new-product-id"}))
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create("tenant-1", {"name": "Widget Pro", "unit_price": 4900})

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "POST"
        assert command.endpoint == "/products"
        assert command.body == {"name": "Widget Pro", "unit_price": 4900}
        assert result == {"id": "new-product-id"}


@pytest.mark.asyncio
async def test_client_update_sends_patch():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"id": "client-42", "name": "Updated Corp"})
        )
        from src.agent.tools.qonto_clients import qonto_client_update

        result = await qonto_client_update("tenant-1", "client-42", {"name": "Updated Corp"})

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "PATCH"
        assert command.endpoint == "/clients/client-42"
        assert command.body == {"name": "Updated Corp"}
        assert result == {"id": "client-42", "name": "Updated Corp"}


@pytest.mark.asyncio
async def test_client_update_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_update

        result = await qonto_client_update("tenant-1", "client-42", {"name": "Fail"})
        assert result == {"error": "Proxy not connected"}
