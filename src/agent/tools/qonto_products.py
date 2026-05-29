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
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.tenant_profile import TenantProfile
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)

# Clé du profil tenant où l'on mémorise le taux de TVA habituel (même mécanisme que l'IBAN).
_PROFILE_VAT_KEY = "default_vat_rate"
_LIBRARY_PAGE_SIZE = 100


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


def _most_common_vat_rate(products: list[dict]) -> str | None:
    """Taux de TVA le plus fréquent de la bibliothèque (chaîne fraction), ou None.

    C'est le « taux habituel de l'entreprise » : Qonto ne l'expose dans aucun réglage
    via l'API, mais il transparaît dans les articles déjà créés. Sur égalité, on garde
    le taux le plus élevé (prudent : l'utilisateur confirme de toute façon).
    """
    counts: Counter[str] = Counter()
    for p in products:
        if not isinstance(p, dict):
            continue
        raw = p.get("vat_rate")
        if raw is None:
            continue
        rate = str(raw).strip()
        if rate:
            counts[rate] += 1
    if not counts:
        return None

    def _rank(item: tuple[str, int]) -> tuple[int, float]:
        rate, count = item
        try:
            numeric = float(rate)
        except ValueError:
            numeric = -1.0
        return count, numeric

    return max(counts.items(), key=_rank)[0]


async def _harvest_vat_rate(tenant_id: str) -> str | None:
    """Déduit le taux habituel depuis les articles existants (scope `product.read`).

    Une seule page suffit pour estimer le taux dominant. Lecture autorisée sans
    `organization.read` — même esprit que la récupération de l'IBAN depuis les factures.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint="/products",
        query={"per_page": str(_LIBRARY_PAGE_SIZE), "page": "1"},
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        logger.info("harvest VAT: list products failed for tenant=%s: %s", tenant_id, response.error)
        return None
    data = response.data or {}
    products = data.get("products")
    return _most_common_vat_rate(products if isinstance(products, list) else [])


async def _get_stored_vat_rate(db: AsyncSession, tenant_uuid: uuid.UUID) -> str | None:
    """Taux habituel déjà mémorisé dans le profil du tenant, le cas échéant."""
    try:
        row = await db.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_uuid))
        profile = row.scalar_one_or_none()
    except Exception:
        logger.exception("read tenant_profile (vat) failed for tenant=%s", tenant_uuid)
        return None
    data = profile.profile_json if profile else None
    if isinstance(data, dict):
        rate = data.get(_PROFILE_VAT_KEY)
        if rate is not None and str(rate).strip():
            return str(rate).strip()
    return None


async def _cache_vat_rate(db: AsyncSession, tenant_uuid: uuid.UUID, rate: str) -> None:
    """Mémorise le taux habituel dans le profil (best-effort, ne bloque jamais la création)."""
    try:
        row = await db.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_uuid))
        profile = row.scalar_one_or_none()
        if profile is None:
            profile = TenantProfile(tenant_id=tenant_uuid, profile_json={})
            db.add(profile)
        data = dict(profile.profile_json) if isinstance(profile.profile_json, dict) else {}
        data[_PROFILE_VAT_KEY] = str(rate)
        profile.profile_json = data
        await db.commit()
    except Exception:
        logger.exception("cache VAT to tenant_profile failed for tenant=%s", tenant_uuid)


async def _resolve_default_vat_rate(
    tenant_id: str, db: AsyncSession | None, tenant_uuid: uuid.UUID | None
) -> str | None:
    """Taux habituel : profil mémorisé → moisson des articles → cache. None si introuvable."""
    if db is not None and tenant_uuid is not None:
        stored = await _get_stored_vat_rate(db, tenant_uuid)
        if stored:
            return stored
    harvested = await _harvest_vat_rate(tenant_id)
    if harvested and db is not None and tenant_uuid is not None:
        await _cache_vat_rate(db, tenant_uuid, harvested)
    return harvested


_ASK_VAT_INSTRUCTION = (
    "Pour créer l'article, il faut un taux de TVA. Je n'ai pas encore ton taux habituel en mémoire "
    "et aucun article existant ne permet de le déduire. Demande UNE SEULE FOIS à l'utilisateur quel "
    "taux appliquer (ex: 20%, 8.5%, 0%), puis rappelle qonto_product_create avec vat_rate au format "
    "décimal (ex: '0.20'). Il sera ensuite mémorisé pour les prochains articles."
)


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
    vat_rate: str | None = None,
    product_type: str = "service",
    currency: str = "EUR",
    unit: str | None = None,
    description: str | None = None,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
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
            Optionnel : si absent, on applique le taux habituel déduit des articles
            existants (et mémorisé), exactement comme l'IBAN. On ne le devine jamais.
        product_type: "service" pour une prestation ou "good" pour un bien matériel.
        currency: Devise ISO (défaut "EUR").
        unit: Unité optionnelle (ex: "day", "hour", "unit").
        description: Description optionnelle.
        db, tenant_uuid: contexte pour lire/mémoriser le taux habituel dans le profil.

    Returns:
        - Si l'article existait déjà : `{...article Qonto..., "existed": True}`
        - Sinon : `{...article créé..., "existed": False}`
        - Si aucun taux de TVA n'est fourni ni déductible : `{"needs_vat": True, "instruction": ...}`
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

    # Étape 2 : pas de doublon → on résout la TVA, puis on construit le payload + crée.
    # TVA non fournie → on applique le taux habituel (profil mémorisé, sinon déduit des articles).
    resolved_vat = str(vat_rate).strip() if vat_rate is not None and str(vat_rate).strip() else None
    if resolved_vat is None:
        resolved_vat = await _resolve_default_vat_rate(tenant_id, db, tenant_uuid)
    if resolved_vat is None:
        return {"needs_vat": True, "instruction": _ASK_VAT_INSTRUCTION}

    payload: dict[str, Any] = {
        "title": title,
        "type": product_type,
        "vat_rate": resolved_vat,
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
