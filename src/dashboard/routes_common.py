"""Infra partagée et helpers de mise en forme du dashboard.

Regroupe ce dont les modules de routes ont besoin en commun (environnement
Jinja, dossiers templates/static, petits helpers purs de formatage et de
normalisation) — sans aucune route, pour éviter les imports circulaires.
"""

import logging
import uuid
from pathlib import Path
from urllib.parse import quote as url_quote

from fastapi.templating import Jinja2Templates

from src.dashboard.invoices import ALLOWED_STATUS_FILTERS
from src.dashboard.sync import sync_full
from src.db import async_session_factory

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(exist_ok=True)
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

_INVOICE_TABLE_LIMIT = 50


def _build_factures_next_url(
    *,
    status: str,
    client_id: str | None,
    search: str | None,
    next_offset: int,
    limit: int,
) -> str:
    """URL du sentinel HTMX pour le prochain batch — préserve les filtres actuels."""
    params: list[tuple[str, str]] = [("status", status)]
    if client_id:
        params.append(("client_id", client_id))
    if search:
        params.append(("search", search))
    params.append(("offset", str(next_offset)))
    params.append(("limit", str(limit)))
    query = "&".join(f"{k}={url_quote(v, safe='')}" for k, v in params)
    return f"api/factures?{query}"


def _normalize_status_filter(raw: str | None) -> str:
    """Sanitize le param `status` : tout ce qui n'est pas dans la whitelist
    retombe sur 'all'. Évite les injections et les valeurs farfelues.
    """
    if raw and raw in ALLOWED_STATUS_FILTERS:
        return raw
    return "all"


async def _run_sync_full(tenant_id_str: str, tenant_uuid: uuid.UUID) -> None:
    """Resync en background avec sa propre session DB (la session de la requête HTTP
    se ferme avant la fin du sync).
    """
    try:
        async with async_session_factory() as session:
            await sync_full(tenant_id_str, session, tenant_uuid)
    except Exception:
        logger.exception("dashboard background sync failed for tenant %s", tenant_uuid)


def _eur_str_to_cents(raw: str | None) -> int | None:
    """Convertit la saisie utilisateur ('12 500', '12500.50', '12,5k', '') en cents.

    Retourne None si vide ou non parsable. On accepte espaces, virgule décimale
    française, point, et le préfixe '€'. Les saisies négatives sont coupées à 0.
    """
    if raw is None:
        return None
    cleaned = raw.replace("€", "").replace(" ", "").replace(",", ".").strip()
    if not cleaned:
        return None
    try:
        eur = float(cleaned)
    except ValueError:
        return None
    if eur < 0:
        return 0
    return int(round(eur * 100))
