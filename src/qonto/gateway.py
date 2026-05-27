"""Passerelle Qonto dual-path : OAuth direct si token, sinon repli proxy WS.

Remplace `ws_manager.send_command` au format identique (WSCommand -> WSResponse)
pour les outils de l'agent. Un tenant avec token OAuth est routé en appel Qonto
direct ; sans token, on retombe sur le proxy WS existant. Migration douce :
aucun changement de comportement côté facturation.
"""

import logging
import uuid

from src.qonto import api_client
from src.qonto.tokens import get_valid_access_token
from src.websocket.protocol import WSCommand, WSResponse

logger = logging.getLogger(__name__)


class QontoGateway:
    async def send_command(self, tenant_id, command: WSCommand) -> WSResponse:
        token = await get_valid_access_token(uuid.UUID(str(tenant_id)))
        if token is not None:
            return await self._via_oauth(token, command)
        # Repli proxy. Import paresseux pour éviter un cycle d'import : les outils
        # importent cette passerelle, qui importerait sinon le serveur WS au chargement.
        from src.websocket.server import ws_manager

        return await ws_manager.send_command(str(tenant_id), command)

    async def _via_oauth(self, token: str, command: WSCommand) -> WSResponse:
        # /health est un endpoint méta : ne PAS taper Qonto (qui répondrait 404),
        # signaler simplement que la connexion OAuth est opérationnelle.
        if command.method.upper() == "GET" and command.endpoint == "/health":
            return WSResponse(id=command.id, status=200, data={"status": "ok", "mode": "oauth"})

        try:
            result = await api_client.api_fetch(
                token, command.method, command.endpoint, body=command.body, query=command.query
            )
            return WSResponse(id=command.id, status=200, data=result)
        except Exception as e:
            # Format identique au proxy (proxy.execute_command) : str(HTTPException)
            # vaut "404: <detail>", ce que _is_qonto_not_found sait reconnaître.
            return WSResponse(id=command.id, status=500, error=str(e))


qonto_gateway = QontoGateway()
