"""Récupération des données Qonto pour la synchro dashboard (lecture seule)."""

import logging
import uuid
from typing import Any

from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)

_PAGE_SIZE = 100
_MAX_PAGES = 200  # garde-fou : 20 000 entrées max par tenant


def _is_qonto_not_found(error: Any) -> bool:
    """Qonto renvoie 404 sur /client_invoices quand l'organisation n'a jamais
    utilisé le module Factures (ou /clients sans clients enregistrés). Pour
    nous, ce n'est pas une vraie erreur — juste « 0 résultat »."""
    if isinstance(error, str) and "404" in error and "not_found" in error:
        return True
    if isinstance(error, dict) and error.get("status") == 404:
        return True
    return False


async def _fetch_pages(tenant_id: str, endpoint: str, key: str) -> list[dict[str, Any]] | None:
    """Récupère toutes les pages d'un endpoint Qonto. Retourne None si erreur,
    [] si l'endpoint répond 404 (= ressource jamais utilisée par le tenant)."""
    items: list[dict[str, Any]] = []
    page = 1
    while page <= _MAX_PAGES:
        command = WSCommand(
            id=str(uuid.uuid4()),
            method="GET",
            endpoint=endpoint,
            query={"page": str(page), "per_page": str(_PAGE_SIZE)},
        )
        response = await ws_manager.send_command(tenant_id, command)
        if response.error:
            if _is_qonto_not_found(response.error):
                logger.info(
                    "dashboard sync: %s returned 404 for tenant=%s — treating as empty list",
                    endpoint,
                    tenant_id,
                )
                return []
            logger.warning(
                "dashboard sync: error fetching %s page %d for tenant=%s: %s",
                endpoint,
                page,
                tenant_id,
                response.error,
            )
            return None
        data = response.data or {}
        batch = data.get(key) or []
        items.extend(batch)
        meta = data.get("meta") or {}
        next_page = meta.get("next_page")
        if not next_page or len(batch) < _PAGE_SIZE:
            break
        page = int(next_page)
    return items
