"""Agent tools for Qonto product/article management via WebSocket proxy.

`qonto_product_create` est en réalité un **find-or-create** : il vérifie
toujours d'abord si un article du même titre existe déjà dans la
bibliothèque Qonto avant de créer. C'est volontaire pour éviter les
doublons même si l'agent saute la phase de recherche manuelle —
le check est dans le code, pas dans une règle de prompt qu'on peut ignorer.
"""

import logging
import unicodedata
import uuid
from typing import Any

from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)


def _normalize_title(s: str | None) -> str:
    """Normalise un titre pour comparaison : strip + lowercase + sans accents."""
    if not s:
        return ""
    decomposed = unicodedata.normalize("NFKD", s)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return ascii_only.strip().lower()


def _extract_product_title(p: dict[str, Any]) -> str:
    """Qonto API utilise `title` mais on tolère aussi `name` par robustesse."""
    return str(p.get("title") or p.get("name") or "")


async def qonto_product_find(tenant_id: str, name: str) -> dict:
    """Search Qonto products/articles by name (returns Qonto's fuzzy results)."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint="/products",
        query={"search": name},
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data


async def qonto_product_create(
    tenant_id: str,
    title: str,
    unit_price_value: str,
    vat_rate: str,
    product_type: str = "service",
    currency: str = "EUR",
    unit: str | None = None,
    description: str | None = None,
) -> dict:
    """Find-or-create un article dans la bibliothèque Qonto.

    Étape 1 — vérification anti-doublon : on cherche d'abord un article du
    même titre (comparaison normalisée : sans accents, casse ignorée). Si
    trouvé → on retourne l'existant avec `existed: True` sans rien créer.

    Étape 2 — création : on construit le payload Qonto correct à partir
    des paramètres simples (pas besoin que l'agent connaisse la structure
    imbriquée `unit_price: {value, currency}`).

    Args:
        title: Titre de l'article (ex: "Étalonnage", "Tournage").
        unit_price_value: Prix unitaire HT en euros sous forme de chaîne
            (ex: "650.00", "1500"). Pas de symbole €.
        vat_rate: Taux de TVA en décimal (ex: "0.20" pour 20%, "0.085" pour 8.5%).
        product_type: "service" pour une prestation ou "good" pour un bien matériel.
        currency: Devise ISO (défaut "EUR").
        unit: Unité optionnelle (ex: "day", "hour", "unit").
        description: Description optionnelle.

    Returns:
        - Si l'article existait déjà : `{...article Qonto..., "existed": True}`
        - Sinon : `{...article créé..., "existed": False}`
        - En cas d'erreur Qonto : `{"error": "..."}`
    """
    # Étape 1 : find par titre (côté Qonto)
    find_resp = await qonto_product_find(tenant_id, title)
    if isinstance(find_resp, dict) and not find_resp.get("error"):
        wanted = _normalize_title(title)
        candidates = find_resp.get("products") or []
        for p in candidates:
            if isinstance(p, dict) and _normalize_title(_extract_product_title(p)) == wanted:
                logger.info(
                    "qonto_product_create: existing match for tenant=%s title=%r → returning existing",
                    tenant_id,
                    title,
                )
                return {**p, "existed": True}

    # Étape 2 : pas de doublon → on construit le payload correct + crée
    payload: dict[str, Any] = {
        "title": title,
        "type": product_type,
        "vat_rate": str(vat_rate),
        "unit_price": {"value": str(unit_price_value), "currency": currency},
    }
    if unit:
        payload["unit"] = unit
    if description:
        payload["description"] = description

    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint="/products",
        body=payload,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}

    data = response.data or {}
    # Qonto wrappe la réponse dans `product` (singulier) — on dépaque pour cohérence avec find.
    if isinstance(data, dict) and "product" in data and isinstance(data["product"], dict):
        return {**data["product"], "existed": False}
    return {**data, "existed": False}
