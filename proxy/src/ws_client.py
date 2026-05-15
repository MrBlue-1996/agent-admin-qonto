"""WebSocket client running on the Railway proxy side.

Connects to the central backend, receives WSCommand messages, executes them
against the Qonto API via api_fetch, and sends back WSResponse messages.
"""

import asyncio
import logging
from typing import Any

import websockets
from pydantic import BaseModel

from src.config import settings
from src.qonto_client import api_fetch
from src.routes.health import health_check

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Protocol models (mirror of src/websocket/protocol.py in the cloud backend)
# ---------------------------------------------------------------------------


class WSCommand(BaseModel):
    id: str  # Request ID for correlation
    method: str  # GET, POST, PATCH, PUT, DELETE
    endpoint: str  # e.g. /quotes
    body: dict | None = None
    query: dict | None = None


class WSResponse(BaseModel):
    id: str
    status: int
    data: Any = None
    error: str | None = None


# ---------------------------------------------------------------------------
# Endpoint rewriting
# ---------------------------------------------------------------------------

_ENDPOINT_REWRITES: dict[str, str] = {
    "/invoices": "/client_invoices",
}


def _rewrite_endpoint(endpoint: str) -> str:
    for prefix, target in _ENDPOINT_REWRITES.items():
        if endpoint == prefix or endpoint.startswith(prefix + "/"):
            return target + endpoint[len(prefix):]
    return endpoint


# ---------------------------------------------------------------------------
# Command execution and connection loop
# ---------------------------------------------------------------------------


async def execute_command(command: WSCommand) -> WSResponse:
    """Execute a command by forwarding it to the Qonto API.

    /health is a proxy-meta endpoint: it must NOT hit Qonto at the same
    path (which 404s) — it reports the proxy's own state and whether the
    Qonto credentials work.
    """
    if command.method.upper() == "GET" and command.endpoint == "/health":
        try:
            data = await health_check()
            return WSResponse(id=command.id, status=200, data=data)
        except Exception as e:
            return WSResponse(id=command.id, status=500, error=str(e))

    try:
        result = await api_fetch(
            command.method,
            _rewrite_endpoint(command.endpoint),
            body=command.body,
            query=command.query,
        )
        return WSResponse(id=command.id, status=200, data=result)
    except Exception as e:
        return WSResponse(id=command.id, status=500, error=str(e))


RECONNECT_BACKOFF_MAX = 5  # seconds; keep low so the agent is reachable 24/7


async def ws_connect() -> None:
    """Connect to the central backend WebSocket with exponential backoff retry.

    The shared token is passed via the ``Authorization: Bearer <token>``
    header — never in the URL — so it doesn't end up in Caddy/Railway access
    logs.

    Uses ping_interval/ping_timeout so the websockets library sends keepalive
    pings every 20s and detects dead connections within 10s — this stops
    Caddy/Railway idle-timeouts from silently killing the WS.

    Backoff is capped at RECONNECT_BACKOFF_MAX seconds: on a real network
    hiccup we want to reconnect fast, not wait up to a minute.
    """
    if not settings.central_ws_url:
        logger.error("CENTRAL_WS_URL is not set — proxy cannot connect to central server")
        return

    # Strip any trailing slash from the URL: the central server's WS route is
    # registered as /ws/{tenant_id} (no trailing slash). A trailing slash here
    # produces a 403 reject loop because Starlette doesn't redirect WS routes.
    url = settings.central_ws_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.shared_token}"}
    backoff = 1
    while True:
        try:
            async with websockets.connect(
                url,
                additional_headers=headers,
                ping_interval=20,
                ping_timeout=10,
                close_timeout=5,
            ) as ws:
                logger.info("WebSocket connected to central backend")
                backoff = 1  # Reset on successful connection
                async for message in ws:
                    command = WSCommand.model_validate_json(message)
                    response = await execute_command(command)
                    await ws.send(response.model_dump_json())
        except Exception as exc:
            delay = min(backoff, RECONNECT_BACKOFF_MAX)
            logger.warning("ws_connect failed: %s — retrying in %ds", exc, delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, RECONNECT_BACKOFF_MAX)
