"""Résolution automatique des items de devis/facture vers la bibliothèque Qonto.

Pour chaque ligne d'un devis/facture, on attache un `product_id` de la
bibliothèque Qonto — soit un article existant, soit un nouveau (création
silencieuse via find-or-create). Évite que Qonto n'ajoute automatiquement
des articles dupliqués dans la bibliothèque à chaque devis créé en libre.

Algorithme :
  1. Récupère toute la bibliothèque Qonto (paginée si besoin).
  2. Match textuel exact normalisé (sans accents, casse ignorée) — gratuit, rapide.
  3. Pour les items qui n'ont pas matché textuellement, **un seul** appel
     Haiku batch décide pour tous les titres restants (matching sémantique :
     "Billet" → "Frais de déplacement", "Cadreur x2" → "Cadreur").
  4. Items "use_existing" → on attache le product_id retenu.
  5. Items "create_new" → find-or-create via qonto_product_create.

L'agent ne fait rien de spécial : il continue à passer des items au format
historique (title/quantity/unit_price/vat_rate). Toute la résolution est
silencieuse côté code.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

import anthropic

from src.agent.tools.qonto_products import (
    _extract_product_title,
    _most_common_vat_rate,
    _normalize_title,
    qonto_product_create,
)
from src.config import settings
from src.observability.llm_usage import record_anthropic
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)

_HAIKU_MODEL = "claude-haiku-4-5-20251001"
_LIBRARY_PAGE_SIZE = 100
_LIBRARY_MAX_PAGES = 50  # safety net


async def list_all_products(tenant_id: str) -> list[dict]:
    """Récupère la bibliothèque Qonto complète, paginée si besoin."""
    all_products: list[dict] = []
    page = 1
    while page <= _LIBRARY_MAX_PAGES:
        command = WSCommand(
            id=str(uuid.uuid4()),
            method="GET",
            endpoint="/products",
            query={"page": str(page), "per_page": str(_LIBRARY_PAGE_SIZE)},
        )
        response = await ws_manager.send_command(tenant_id, command)
        if response.error:
            logger.warning(
                "library list page=%d for tenant=%s failed: %s",
                page,
                tenant_id,
                response.error,
            )
            break
        data = response.data or {}
        products = data.get("products") or []
        if not products:
            break
        all_products.extend(p for p in products if isinstance(p, dict))
        meta = data.get("meta") or {}
        total_pages = int(meta.get("total_pages") or 1)
        if page >= total_pages:
            break
        page += 1
    return all_products


def _format_library_for_prompt(library: list[dict]) -> str:
    lines = []
    for p in library:
        title = _extract_product_title(p)
        if not title:
            continue
        pid = p.get("id", "?")
        desc = (p.get("description") or "").strip()
        if desc:
            lines.append(f'- id={pid} | title="{title}" | desc="{desc[:80]}"')
        else:
            lines.append(f'- id={pid} | title="{title}"')
    return "\n".join(lines) if lines else "(bibliothèque vide)"


async def _semantic_match_batch(
    titles: list[str],
    library: list[dict],
    *,
    tenant_id: uuid.UUID | str | None = None,
) -> dict[str, dict[str, Any]]:
    """Un seul appel Haiku qui décide pour TOUS les titres en batch.

    Retourne `{title: {"action": "use_existing", "product_id": "..."} | {"action": "create_new"}}`.
    En cas d'échec, fallback sur "create_new" pour tous (sécurité : ne bloque jamais).
    """
    if not titles:
        return {}
    if not library:
        return {t: {"action": "create_new"} for t in titles}

    library_summary = _format_library_for_prompt(library)
    titles_json = json.dumps(titles, ensure_ascii=False)

    prompt = (
        "Tu es un matcher d'articles. Voici la bibliothèque d'articles existants "
        "d'un freelance (un par ligne) :\n\n"
        f"{library_summary}\n\n"
        "Voici les titres à matcher :\n"
        f"{titles_json}\n\n"
        "Pour chaque titre, décide s'il correspond SÉMANTIQUEMENT à un article "
        "déjà dans la bibliothèque (synonymes, variantes de quantité, abréviations, "
        "reformulations) :\n"
        "- 'Billet' = 'Frais de déplacement' → use_existing\n"
        "- 'Cadreur x2' = 'Cadreur' (même service, juste quantité) → use_existing\n"
        "- 'Postprod' = 'Post-production' (abréviation) → use_existing\n"
        "- 'Caméraman' = 'Cadreur' (synonyme) → use_existing\n"
        "- 'Tournage drone' vs 'Tournage' → create_new (variante substantielle)\n"
        "- Service vraiment différent → create_new\n\n"
        "Réponds UNIQUEMENT avec un objet JSON dont les clés sont exactement les titres "
        "à matcher (mêmes accents, même casse). Format :\n"
        '{"<titre>": {"action": "use_existing", "product_id": "<id>"} | '
        '{"action": "create_new"}}\n\n'
        "Pas de markdown, pas de fence ```, pas de commentaire avant/après."
    )

    try:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        response = await client.messages.create(
            model=_HAIKU_MODEL,
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        asyncio.create_task(
            record_anthropic(
                response,
                tenant_id=tenant_id,
                model=_HAIKU_MODEL,
                context="library_resolver",
            )
        )
        raw = response.content[0].text if response.content else ""
        decisions = json.loads(raw)
        if not isinstance(decisions, dict):
            raise ValueError("decisions is not a dict")
    except Exception as exc:
        logger.warning(
            "semantic matching failed for tenant=%s (%s) — fallback create_new",
            tenant_id,
            exc,
        )
        return {t: {"action": "create_new"} for t in titles}

    # Sécurise chaque entrée : si manquante ou mal formée, fallback create_new.
    safe: dict[str, dict[str, Any]] = {}
    library_ids = {str(p.get("id")) for p in library if p.get("id")}
    for t in titles:
        d = decisions.get(t)
        if not isinstance(d, dict):
            safe[t] = {"action": "create_new"}
            continue
        action = d.get("action")
        if action == "use_existing":
            pid = str(d.get("product_id") or "")
            if pid and pid in library_ids:
                safe[t] = {"action": "use_existing", "product_id": pid}
            else:
                # LLM a halluciné un product_id → fallback safe
                safe[t] = {"action": "create_new"}
        else:
            safe[t] = {"action": "create_new"}
    return safe


def _extract_unit_price(item: dict) -> tuple[str, str]:
    """Retourne (value, currency) à partir d'un item, robuste aux 2 formats Qonto."""
    raw = item.get("unit_price")
    if isinstance(raw, dict):
        return str(raw.get("value") or "0"), str(raw.get("currency") or "EUR")
    if raw is not None:
        return str(raw), "EUR"
    return "0", "EUR"


async def resolve_items_to_library(tenant_id: str, items: list[dict]) -> list[dict]:
    """Pour chaque item sans `product_id`, attache un product_id de la biblio Qonto.

    Modifie `items` in-place (et retourne la même liste pour chaining ergonomique).
    Étapes :
      1. Récupère la biblio.
      2. Match textuel exact normalisé.
      3. Pour le reste, un seul appel Haiku batch.
      4. Soit use_existing → set product_id ; soit create_new → find-or-create.

    Si la biblio Qonto est inaccessible (proxy down…), on laisse les items
    tels quels — le devis sera quand même créé, juste sans liaison biblio.
    """
    if not items:
        return items
    to_resolve = [it for it in items if isinstance(it, dict) and not it.get("product_id") and it.get("title")]
    if not to_resolve:
        return items

    library = await list_all_products(tenant_id)

    # Étape match textuel exact normalisé (gratuit)
    needs_semantic: list[dict] = []
    for item in to_resolve:
        title = str(item.get("title") or "")
        wanted = _normalize_title(title)
        match = next(
            (p for p in library if _normalize_title(_extract_product_title(p)) == wanted),
            None,
        )
        if match and match.get("id"):
            item["product_id"] = str(match["id"])
        else:
            needs_semantic.append(item)

    # Étape match sémantique batch
    if needs_semantic:
        titles = [str(it.get("title") or "") for it in needs_semantic]
        decisions = await _semantic_match_batch(titles, library, tenant_id=tenant_id)
        # Taux de TVA habituel déduit de la bibliothèque déjà chargée — sert de défaut
        # pour un article auto-créé sans TVA (au lieu de 0 %, qui serait faux).
        default_vat = _most_common_vat_rate(library)

        for item in needs_semantic:
            title = str(item.get("title") or "")
            decision = decisions.get(title, {"action": "create_new"})
            if decision.get("action") == "use_existing" and decision.get("product_id"):
                item["product_id"] = decision["product_id"]
                logger.info(
                    "library_resolver: semantic match for tenant=%s title=%r → product_id=%s",
                    tenant_id,
                    title,
                    decision["product_id"],
                )
                continue

            # create_new → find-or-create via qonto_product_create
            unit_price_value, currency = _extract_unit_price(item)
            item_vat = item.get("vat_rate")
            vat_rate = str(item_vat).strip() if item_vat is not None and str(item_vat).strip() else default_vat
            product = await qonto_product_create(
                tenant_id,
                title=title,
                unit_price_value=unit_price_value,
                vat_rate=vat_rate,
                product_type="service",
                currency=currency,
            )
            if isinstance(product, dict) and not product.get("error") and product.get("id"):
                item["product_id"] = str(product["id"])
                logger.info(
                    "library_resolver: created/found in library for tenant=%s title=%r → product_id=%s",
                    tenant_id,
                    title,
                    product["id"],
                )
            else:
                logger.warning(
                    "library_resolver: failed to resolve title=%r for tenant=%s — item left unattached",
                    title,
                    tenant_id,
                )

    return items
