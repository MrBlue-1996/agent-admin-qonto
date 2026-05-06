"""Tests for the proxy WebSocket client command dispatcher."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import settings
from src.ws_client import WSCommand, execute_command, ws_connect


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


# ---------------------------------------------------------------------------
# Auth header tests for ws_connect
# ---------------------------------------------------------------------------


class _BreakLoop(BaseException):
    """Subclass of BaseException so it bypasses the ``except Exception``
    backoff handler in ``ws_connect`` and lets the test inspect the call."""


@pytest.mark.asyncio
async def test_ws_connect_passes_bearer_token_in_header_not_url(monkeypatch):
    """The shared token must travel in ``Authorization: Bearer <token>``,
    never in the URL — query strings end up in proxy and load-balancer logs.
    """
    monkeypatch.setattr(settings, "central_ws_url", "wss://central.example/ws/abc")
    monkeypatch.setattr(settings, "shared_token", "test-token-xyz")

    fake_connect = MagicMock(side_effect=_BreakLoop)

    with patch("src.ws_client.websockets.connect", fake_connect), pytest.raises(_BreakLoop):
        await ws_connect()

    fake_connect.assert_called_once()
    args, kwargs = fake_connect.call_args
    url_arg = args[0] if args else kwargs.get("uri")

    assert url_arg == "wss://central.example/ws/abc"
    assert "token=" not in url_arg  # token must NOT leak into the URL
    assert kwargs.get("additional_headers") == {"Authorization": "Bearer test-token-xyz"}


@pytest.mark.asyncio
async def test_ws_connect_returns_early_when_url_unset(monkeypatch):
    """Without CENTRAL_WS_URL the proxy must not attempt to connect or
    spin in a backoff loop — it just logs and returns."""
    monkeypatch.setattr(settings, "central_ws_url", "")

    fake_connect = MagicMock()

    with patch("src.ws_client.websockets.connect", fake_connect):
        await ws_connect()

    fake_connect.assert_not_called()
