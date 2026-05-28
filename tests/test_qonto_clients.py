"""Tests for qonto_clients agent tools."""

from unittest.mock import AsyncMock, patch

import pytest

from src.websocket.protocol import WSResponse


@pytest.mark.asyncio
async def test_client_create_defaults_currency_and_locale():
    """À la création, currency=EUR et locale=fr sont posés s'ils manquent (requis pour facturer)."""
    mock_response = WSResponse(id="any", status=200, data={"client": {"id": "c1"}})

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_clients import qonto_client_create

        await qonto_client_create("tenant-1", {"name": "INOV CORPORATION", "type": "company"})

    body = mock_ws.send_command.call_args[0][1].body
    assert body["currency"] == "EUR"
    assert body["locale"] == "fr"


@pytest.mark.asyncio
async def test_client_create_preserves_explicit_currency_and_locale():
    """Des currency/locale explicites ne sont pas écrasés par les défauts."""
    mock_response = WSResponse(id="any", status=200, data={"client": {"id": "c2"}})

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_clients import qonto_client_create

        await qonto_client_create("tenant-1", {"name": "ACME UK", "currency": "GBP", "locale": "en"})

    body = mock_ws.send_command.call_args[0][1].body
    assert body["currency"] == "GBP"
    assert body["locale"] == "en"
