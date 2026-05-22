"""Boucles de fond du dashboard.

Wired into `src/main.py::lifespan`. Deux boucles longues durée :

  - `daily_full_resync_loop` : tous les jours à 6h UTC, sync_full pour chaque
    tenant actif. Rattrape les changements externes type « client a payé par
    virement » qu'aucun hook ne peut détecter.
  - `monthly_recap_loop` : check toutes les 30 min ; si on est à J-1 fin de mois
    entre 18h et 20h America/Montreal, envoie le récap mensuel sur Telegram
    (avec dedup pour ne pas envoyer 2 fois).

Les deux boucles attrapent toutes les exceptions par tenant : un tenant qui
plante n'arrête pas la boucle pour les autres.
"""

import asyncio
import calendar
import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from src.db import async_session_factory
from src.models.tenant import Tenant

logger = logging.getLogger(__name__)

MONTREAL = ZoneInfo("America/Montreal")

# Heure cible du resync quotidien (UTC).
_DAILY_RESYNC_HOUR_UTC = 6
# Fenêtre d'envoi du récap mensuel, en heure de Montréal.
_RECAP_WINDOW_START_HOUR_MONTREAL = 18
_RECAP_WINDOW_END_HOUR_MONTREAL = 20
# Cadence de check du récap mensuel.
_RECAP_CHECK_INTERVAL_SECONDS = 30 * 60
# Rétention du journal des appels d'outils + heure de purge quotidienne (UTC).
_TOOL_CALL_LOG_RETENTION_DAYS = 30
_PURGE_HOUR_UTC = 4


def _seconds_until_next_daily_resync(now: datetime | None = None) -> float:
    """Calcule le nombre de secondes jusqu'au prochain 6h UTC.

    Si on est exactement à 6h UTC, on renvoie 24h pour ne pas tirer 2 fois.
    """
    now = now or datetime.now(UTC)
    target = now.replace(hour=_DAILY_RESYNC_HOUR_UTC, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def _list_active_tenants() -> list[Tenant]:
    """Liste tous les tenants en onboarding_step=active.

    Les tenants encore en `paid` ou `pending` n'ont pas encore validé leur
    proxy Qonto, donc rien à sync.
    """
    async with async_session_factory() as session:
        rows = await session.execute(select(Tenant).where(Tenant.onboarding_step == "active"))
        return list(rows.scalars().all())


async def _resync_one_tenant(tenant: Tenant) -> None:
    """Lance sync_full pour un tenant — utilise sa propre session DB."""
    from src.dashboard.sync import sync_full

    try:
        async with async_session_factory() as session:
            await sync_full(str(tenant.id), session, tenant.id)
    except Exception:
        logger.exception("daily resync failed for tenant=%s", tenant.id)


async def daily_full_resync_loop() -> None:
    """Boucle infinie : dort jusqu'au prochain 6h UTC, puis resync tous les tenants."""
    logger.info("dashboard daily resync loop started")
    while True:
        sleep_secs = _seconds_until_next_daily_resync()
        logger.info("dashboard daily resync: next run in %.0fs (~%.1fh)", sleep_secs, sleep_secs / 3600)
        try:
            await asyncio.sleep(sleep_secs)
        except asyncio.CancelledError:
            logger.info("dashboard daily resync loop cancelled")
            raise

        tenants = await _list_active_tenants()
        logger.info("dashboard daily resync: starting for %d tenant(s)", len(tenants))
        for tenant in tenants:
            await _resync_one_tenant(tenant)
        logger.info("dashboard daily resync: done")


def _is_recap_window(now_montreal: datetime) -> bool:
    """True si on est dans la fenêtre d'envoi du récap.

    Conditions cumulées :
      - heure Montréal dans [18h, 20h[
      - aujourd'hui = avant-dernier jour du mois (« J-1 avant la fin »)
    Pour mai (31 jours) : 30 mai. Pour février non-bissextile : 27 février.
    """
    if not _RECAP_WINDOW_START_HOUR_MONTREAL <= now_montreal.hour < _RECAP_WINDOW_END_HOUR_MONTREAL:
        return False
    last_day = calendar.monthrange(now_montreal.year, now_montreal.month)[1]
    return now_montreal.day == last_day - 1


async def monthly_recap_loop() -> None:
    """Boucle infinie : check toutes les 30 min si on doit envoyer un récap.

    Implémentation détaillée + dedup dans `src/dashboard/recap.py`.
    """
    from src.dashboard.recap import send_monthly_recaps_if_due

    logger.info("dashboard monthly recap loop started")
    while True:
        try:
            now_montreal = datetime.now(MONTREAL)
            if _is_recap_window(now_montreal):
                logger.info("dashboard monthly recap: window hit at %s Montréal", now_montreal.isoformat())
                await send_monthly_recaps_if_due(now_montreal)
        except Exception:
            logger.exception("monthly_recap_loop iteration failed")

        try:
            await asyncio.sleep(_RECAP_CHECK_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            logger.info("dashboard monthly recap loop cancelled")
            raise


def _seconds_until_next_purge(now: datetime | None = None) -> float:
    """Secondes jusqu'au prochain passage à `_PURGE_HOUR_UTC` UTC.

    À l'heure pile, renvoie 24h pour ne pas tirer deux fois.
    """
    now = now or datetime.now(UTC)
    target = now.replace(hour=_PURGE_HOUR_UTC, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def purge_tool_call_logs(session, now: datetime | None = None) -> int:
    """Supprime les appels d'outils de plus de `_TOOL_CALL_LOG_RETENTION_DAYS` jours.

    Prend la session en paramètre (testable) ; ne commit pas — l'appelant commit.
    Renvoie le nombre de lignes supprimées.
    """
    from sqlalchemy import delete

    from src.models.tool_call_log import ToolCallLog

    cutoff = (now or datetime.now(UTC)) - timedelta(days=_TOOL_CALL_LOG_RETENTION_DAYS)
    res = await session.execute(delete(ToolCallLog).where(ToolCallLog.created_at < cutoff))
    return res.rowcount or 0


async def purge_tool_call_logs_loop() -> None:
    """Boucle infinie : chaque jour à `_PURGE_HOUR_UTC` UTC, purge le journal d'outils."""
    logger.info("tool_call_logs purge loop started")
    while True:
        sleep_secs = _seconds_until_next_purge()
        logger.info("tool_call_logs purge: next run in %.0fs (~%.1fh)", sleep_secs, sleep_secs / 3600)
        try:
            await asyncio.sleep(sleep_secs)
        except asyncio.CancelledError:
            logger.info("tool_call_logs purge loop cancelled")
            raise

        try:
            async with async_session_factory() as session:
                deleted = await purge_tool_call_logs(session)
                await session.commit()
            logger.info(
                "tool_call_logs purge: deleted %d rows older than %d days", deleted, _TOOL_CALL_LOG_RETENTION_DAYS
            )
        except Exception:
            logger.exception("tool_call_logs purge failed")
