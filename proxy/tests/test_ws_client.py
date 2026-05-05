"""Tests for the proxy WebSocket client command dispatcher."""

from unittest.mock import AsyncMock, patch

import pytest

from src.ws_client import WSCommand, execute_command


@pytest.mark.asyncio
async def test_health_command_uses_local_handler_not_qonto():
    """A /health WS command must NOT be forwarded to the Qonto API.

    The central server probes the proxy via WSCommand(GET /health) every
    5 minutes; forwarding that to https://thirdparty.qonto.com/v2/health
    404s and produces a fake "proxy down" alert. The proxy must answer
    locally with its own status.
    """
    fake_health = {"status": "ok", "qonto_connected": True}

    with (
        patch("src.ws_client.health_check", AsyncMock(return_value=fake_health)) as mock_health,
        patch("src.ws_client.api_fetch", AsyncMock()) as mock_api,
    ):
        cmd = WSCommand(id="h1", method="GET", endpoint="/health")
        resp = await execute_command(cmd)

    assert resp.status == 200
    assert resp.data == fake_health
    mock_health.assert_awaited_once()
    mock_api.assert_not_called()


@pytest.mark.asyncio
async def test_health_command_returns_500_if_local_handler_raises():
    with (
        patch("src.ws_client.health_check", AsyncMock(side_effect=RuntimeError("boom"))),
        patch("src.ws_client.api_fetch", AsyncMock()) as mock_api,
    ):
        cmd = WSCommand(id="h2", method="GET", endpoint="/health")
        resp = await execute_command(cmd)

    assert resp.status == 500
    assert "boom" in (resp.error or "")
    mock_api.assert_not_called()


@pytest.mark.asyncio
async def test_non_health_command_is_forwarded_to_qonto():
    with (
        patch("src.ws_client.api_fetch", AsyncMock(return_value={"quotes": []})) as mock_api,
        patch("src.ws_client.health_check", AsyncMock()) as mock_health,
    ):
        cmd = WSCommand(id="q1", method="GET", endpoint="/quotes", query={"page": 1})
        resp = await execute_command(cmd)

    assert resp.status == 200
    assert resp.data == {"quotes": []}
    mock_api.assert_awaited_once_with("GET", "/quotes", body=None, query={"page": 1})
    mock_health.assert_not_called()


@pytest.mark.asyncio
async def test_non_get_health_endpoint_is_forwarded_to_qonto():
    """Only GET /health is special-cased; e.g. POST /health stays a regular forward."""
    with (
        patch("src.ws_client.api_fetch", AsyncMock(return_value={})) as mock_api,
        patch("src.ws_client.health_check", AsyncMock()) as mock_health,
    ):
        cmd = WSCommand(id="p1", method="POST", endpoint="/health")
        await execute_command(cmd)

    mock_api.assert_awaited_once()
    mock_health.assert_not_called()
