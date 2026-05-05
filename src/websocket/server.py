"""WebSocket server manager for the central backend."""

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
        self.connections: dict[str, WebSocket] = {}  # tenant_id -> websocket

    async def connect(self, tenant_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections[tenant_id] = websocket

    def disconnect(self, tenant_id: str) -> None:
        self.connections.pop(tenant_id, None)

    async def send_command(self, tenant_id: str, command: WSCommand) -> WSResponse:
        ws = self.connections.get(tenant_id)
        if not ws:
            return WSResponse(id=command.id, status=503, error="Proxy not connected")
        await ws.send_text(command.model_dump_json())
        response_text = await ws.receive_text()
        return WSResponse.model_validate_json(response_text)


ws_manager = WSManager()


async def websocket_endpoint(websocket: WebSocket, tenant_id: str) -> None:
    """FastAPI WebSocket endpoint handler — to be registered in main.py."""
    token = websocket.query_params.get("token")

    # Validate token against DB
    token_valid = False
    async for session in get_db():
        result = await session.execute(
            select(ProxyConnection).where(ProxyConnection.tenant_id == _uuid.UUID(tenant_id))
        )
        proxy_conn = result.scalar_one_or_none()
        if proxy_conn and token and verify_token(token, proxy_conn.shared_token_hash):
            token_valid = True
        break

    if not token_valid:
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
            await websocket.receive_text()  # Keep alive / handle pings
    except WebSocketDisconnect:
        ws_manager.disconnect(tenant_id)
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
