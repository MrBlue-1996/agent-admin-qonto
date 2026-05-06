"""WebSocket server manager for the central backend."""

import asyncio
import logging
import uuid as _uuid

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy import select

from src.db import get_db
from src.models.proxy import ProxyConnection
from src.security.tokens import verify_token
from src.websocket.protocol import WSCommand, WSResponse

logger = logging.getLogger(__name__)


class WSManager:
    def __init__(self) -> None:
        self.connections: dict[str, WebSocket] = {}
        # Per-tenant lock so concurrent send_command calls cannot interleave
        # send_text/receive_text frames and pick up each other's responses.
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, tenant_id: str) -> asyncio.Lock:
        lock = self._locks.get(tenant_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[tenant_id] = lock
        return lock

    async def connect(self, tenant_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections[tenant_id] = websocket

    def disconnect(self, tenant_id: str, ws: WebSocket | None = None) -> None:
        current = self.connections.get(tenant_id)
        if ws is not None and current is not ws:
            return
        self.connections.pop(tenant_id, None)
        self._locks.pop(tenant_id, None)

    async def _force_close(self, tenant_id: str, ws: WebSocket) -> None:
        """Drop the WS from the manager AND close it on the wire so the
        proxy's read loop breaks and triggers an immediate reconnect."""
        self.disconnect(tenant_id, ws)
        try:
            await ws.close()
        except Exception:
            pass

    async def send_command(self, tenant_id: str, command: WSCommand) -> WSResponse:
        ws = self.connections.get(tenant_id)
        if not ws:
            logger.warning(
                "send_command(%s %s) for tenant %s: no WS in cache",
                command.method,
                command.endpoint,
                tenant_id,
            )
            return WSResponse(id=command.id, status=503, error="Proxy not connected")
        async with self._lock_for(tenant_id):
            # Re-check after acquiring the lock: another coroutine could have
            # disconnected this tenant while we were waiting.
            if self.connections.get(tenant_id) is not ws:
                return WSResponse(id=command.id, status=503, error="Proxy not connected")
            try:
                await ws.send_text(command.model_dump_json())
                response_text = await asyncio.wait_for(ws.receive_text(), timeout=35.0)
                return WSResponse.model_validate_json(response_text)
            except TimeoutError:
                logger.warning(
                    "send_command(%s %s) for tenant %s: 35s timeout — proxy unresponsive",
                    command.method,
                    command.endpoint,
                    tenant_id,
                )
                await self._force_close(tenant_id, ws)
                return WSResponse(id=command.id, status=504, error="Proxy timeout")
            except WebSocketDisconnect:
                logger.warning(
                    "send_command(%s %s) for tenant %s: WS disconnected mid-request",
                    command.method,
                    command.endpoint,
                    tenant_id,
                )
                await self._force_close(tenant_id, ws)
                return WSResponse(id=command.id, status=503, error="Proxy disconnected")
            except Exception as e:
                logger.exception(
                    "send_command(%s %s) for tenant %s: unexpected error",
                    command.method,
                    command.endpoint,
                    tenant_id,
                )
                await self._force_close(tenant_id, ws)
                return WSResponse(id=command.id, status=503, error=str(e))


ws_manager = WSManager()


async def websocket_endpoint(websocket: WebSocket, tenant_id: str) -> None:
    """FastAPI WebSocket endpoint handler — to be registered in main.py.

    Accepts the proxy shared token via ``Authorization: Bearer <token>``.
    A query-string ``?token=`` fallback is kept temporarily for in-flight
    proxies still on the old protocol — every fallback hit emits a warning
    so we know when it's safe to remove. A follow-up commit will drop the
    fallback once logs show no usage.
    """
    client_host = websocket.client.host if websocket.client else "?"

    token: str | None = None
    auth_header = websocket.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip() or None

    if token is None:
        token = websocket.query_params.get("token")
        if token:
            logger.warning(
                "WS auth via deprecated query-string token for tenant_id=%s from %s — proxy needs upgrade",
                tenant_id,
                client_host,
            )

    try:
        tenant_uuid = _uuid.UUID(tenant_id)
    except ValueError:
        logger.warning("WS auth: malformed tenant_id=%r from %s", tenant_id, client_host)
        await websocket.close(code=4001)
        return

    # Validate token against DB
    token_valid = False
    async for session in get_db():
        result = await session.execute(select(ProxyConnection).where(ProxyConnection.tenant_id == tenant_uuid))
        proxy_conn = result.scalar_one_or_none()
        if proxy_conn and token and verify_token(token, proxy_conn.shared_token_hash):
            token_valid = True
        break

    if not token_valid:
        logger.warning("WS auth failed for tenant_id=%s from %s", tenant_id, client_host)
        await websocket.close(code=4001)
        return

    await ws_manager.connect(tenant_id, websocket)

    # Mark as connected
    async for session in get_db():
        result = await session.execute(
            select(ProxyConnection).where(ProxyConnection.tenant_id == _uuid.UUID(tenant_id))
        )
        proxy_conn = result.scalar_one_or_none()
        if proxy_conn:
            proxy_conn.is_connected = True
            await session.commit()
        break

    # Activate tenant on first proxy connection
    try:
        from src.telegram.onboarding import activate_tenant_on_proxy_connect

        async for session in get_db():
            bot = None
            try:
                from src.main import bot_app

                if bot_app:
                    bot = bot_app.bot
            except Exception:
                pass
            if bot:
                await activate_tenant_on_proxy_connect(session, tenant_id, bot)
            break
    except Exception:
        logger.exception("Failed to activate tenant %s on proxy connect", tenant_id)

    try:
        while True:
            await asyncio.sleep(30)
    except Exception:
        ws_manager.disconnect(tenant_id, websocket)
        # Mark as disconnected
        async for session in get_db():
            result = await session.execute(
                select(ProxyConnection).where(ProxyConnection.tenant_id == _uuid.UUID(tenant_id))
            )
            proxy_conn = result.scalar_one_or_none()
            if proxy_conn:
                proxy_conn.is_connected = False
                await session.commit()
            break
