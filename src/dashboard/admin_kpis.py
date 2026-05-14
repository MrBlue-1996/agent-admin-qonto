"""Agrégats SQL pour la page admin /dashboard/admin/tokens.

Toutes les requêtes ramènent du SUM/GROUP BY directement en DB. Le coût est
stocké en USD ; on convertit en EUR via `settings.eur_usd_rate` au moment
de la réponse, pour rester cohérent quand on fera évoluer le taux.
"""

from __future__ import annotations

import calendar
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.llm_usage import LLMUsageLog
from src.models.tenant import Tenant

# Toutes les agrégations d'affichage (mois courant, bornes, buckets jour/mois)
# sont calées sur l'heure locale de Montréal. Le stockage en DB reste en UTC.
MONTREAL = ZoneInfo("America/Montreal")
_MONTREAL_TZ_NAME = "America/Montreal"


def usd_to_eur(usd: Decimal | float | int | None) -> Decimal:
    if usd is None:
        return Decimal("0")
    return (Decimal(str(usd)) * Decimal(str(settings.eur_usd_rate))).quantize(Decimal("0.01"))


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    """Retourne (debut_mois_inclus, debut_mois_suivant_exclu) en heure de Montréal."""
    start = datetime(year, month, 1, tzinfo=MONTREAL)
    next_month = month + 1
    next_year = year
    if next_month == 13:
        next_month = 1
        next_year += 1
    end = datetime(next_year, next_month, 1, tzinfo=MONTREAL)
    return start, end


@dataclass
class TenantCostRow:
    tenant_id: uuid.UUID | None
    tenant_name: str
    cost_eur: Decimal
    billable_tokens: int  # input + output, ce que l'utilisateur "consomme" intuitivement
    cache_write_tokens: int  # cache_creation_input_tokens (système prompt mis en cache, payé à 1.25× input)
    cache_read_tokens: int  # cache_read_input_tokens (relecture du cache à chaque appel, payé à 0.10× input)
    calls: int

    @property
    def total_tokens(self) -> int:
        """Somme des 4 catégories — gardé pour les graphes historiques."""
        return self.billable_tokens + self.cache_write_tokens + self.cache_read_tokens


@dataclass
class MonthCell:
    year: int
    month: int
    billable_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int
    cost_eur: Decimal

    @property
    def total_tokens(self) -> int:
        return self.billable_tokens + self.cache_write_tokens + self.cache_read_tokens


@dataclass
class DailyCostRow:
    day: date
    cost_eur: Decimal
    billable_tokens: int
    cache_write_tokens: int
    cache_read_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.billable_tokens + self.cache_write_tokens + self.cache_read_tokens


def _billable_tokens_expr():
    """Tokens 'facturés' au sens intuitif : input neuf + output. Exclut le cache.

    Le `cache_read_input_tokens` est juste un replay du système prompt à chaque
    tool-call, donc le sommer ferait apparaître des montants × 5 à × 20 ce qui
    confond l'utilisateur. Le coût reste exact, lui, parce qu'il est calculé
    par catégorie au moment de l'insert (cf. observability/pricing.py).
    """
    return func.coalesce(func.sum(LLMUsageLog.input_tokens), 0) + func.coalesce(func.sum(LLMUsageLog.output_tokens), 0)


def _cache_write_tokens_expr():
    return func.coalesce(func.sum(LLMUsageLog.cache_creation_input_tokens), 0)


def _cache_read_tokens_expr():
    return func.coalesce(func.sum(LLMUsageLog.cache_read_input_tokens), 0)


async def total_cost_eur_for_month(db: AsyncSession, year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    stmt = select(func.coalesce(func.sum(LLMUsageLog.cost_usd), 0)).where(
        LLMUsageLog.created_at >= start,
        LLMUsageLog.created_at < end,
    )
    total_usd = (await db.execute(stmt)).scalar_one()
    return usd_to_eur(total_usd)


async def total_cost_eur_for_month_for_tenant(db: AsyncSession, tenant_id: uuid.UUID, year: int, month: int) -> Decimal:
    start, end = _month_bounds(year, month)
    stmt = select(func.coalesce(func.sum(LLMUsageLog.cost_usd), 0)).where(
        LLMUsageLog.tenant_id == tenant_id,
        LLMUsageLog.created_at >= start,
        LLMUsageLog.created_at < end,
    )
    total_usd = (await db.execute(stmt)).scalar_one()
    return usd_to_eur(total_usd)


async def monthly_costs(db: AsyncSession, n_months: int = 12) -> list[MonthCell]:
    """Renvoie n_months derniers mois (mois courant inclus), du plus ancien au plus récent.

    Les mois sans données apparaissent à 0 (utile pour le graphique).
    """
    today = datetime.now(MONTREAL).date()
    cur_year = today.year
    cur_month = today.month

    pairs: list[tuple[int, int]] = []
    y, m = cur_year, cur_month
    for _ in range(n_months):
        pairs.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    pairs.reverse()

    earliest_year, earliest_month = pairs[0]
    start, _ = _month_bounds(earliest_year, earliest_month)

    created_local = func.timezone(_MONTREAL_TZ_NAME, LLMUsageLog.created_at)
    year_expr = func.extract("year", created_local)
    month_expr = func.extract("month", created_local)

    stmt = (
        select(
            year_expr.label("y"),
            month_expr.label("m"),
            _billable_tokens_expr().label("billable"),
            _cache_write_tokens_expr().label("cache_write"),
            _cache_read_tokens_expr().label("cache_read"),
            func.coalesce(func.sum(LLMUsageLog.cost_usd), 0).label("usd"),
        )
        .where(LLMUsageLog.created_at >= start)
        .group_by(year_expr, month_expr)
    )
    rows = (await db.execute(stmt)).all()
    by_pair = {
        (int(r.y), int(r.m)): (
            int(r.billable or 0),
            int(r.cache_write or 0),
            int(r.cache_read or 0),
            Decimal(str(r.usd or 0)),
        )
        for r in rows
    }

    return [
        MonthCell(
            year=y,
            month=m,
            billable_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[0],
            cache_write_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[1],
            cache_read_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[2],
            cost_eur=usd_to_eur(by_pair.get((y, m), (0, 0, 0, Decimal("0")))[3]),
        )
        for y, m in pairs
    ]


async def cost_per_tenant_for_month(db: AsyncSession, year: int, month: int) -> list[TenantCostRow]:
    """Liste des tenants ayant consommé sur le mois donné, triée par coût décroissant.

    Inclut les lignes sans tenant_id (système) sous le label « (système) ».
    """
    start, end = _month_bounds(year, month)

    cost_expr = func.coalesce(func.sum(LLMUsageLog.cost_usd), 0).label("usd")
    calls_expr = func.count(LLMUsageLog.id).label("calls")

    stmt = (
        select(
            LLMUsageLog.tenant_id,
            Tenant.name,
            _billable_tokens_expr().label("billable"),
            _cache_write_tokens_expr().label("cache_write"),
            _cache_read_tokens_expr().label("cache_read"),
            cost_expr,
            calls_expr,
        )
        .join(Tenant, Tenant.id == LLMUsageLog.tenant_id, isouter=True)
        .where(
            LLMUsageLog.created_at >= start,
            LLMUsageLog.created_at < end,
        )
        .group_by(LLMUsageLog.tenant_id, Tenant.name)
        .order_by(cost_expr.desc())
    )
    rows = (await db.execute(stmt)).all()

    return [
        TenantCostRow(
            tenant_id=r.tenant_id,
            tenant_name=r.name or "(système)",
            cost_eur=usd_to_eur(r.usd),
            billable_tokens=int(r.billable or 0),
            cache_write_tokens=int(r.cache_write or 0),
            cache_read_tokens=int(r.cache_read or 0),
            calls=int(r.calls or 0),
        )
        for r in rows
    ]


async def daily_costs_for_tenant(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    year: int,
    month: int,
) -> list[DailyCostRow]:
    """Détail jour par jour pour un tenant donné, sur un mois.

    Les jours sans données du mois sont remplis à 0.
    """
    start, end = _month_bounds(year, month)

    day_expr = func.date_trunc(
        "day",
        func.timezone(_MONTREAL_TZ_NAME, LLMUsageLog.created_at),
    ).label("day")
    stmt = (
        select(
            day_expr,
            _billable_tokens_expr().label("billable"),
            _cache_write_tokens_expr().label("cache_write"),
            _cache_read_tokens_expr().label("cache_read"),
            func.coalesce(func.sum(LLMUsageLog.cost_usd), 0).label("usd"),
        )
        .where(
            LLMUsageLog.tenant_id == tenant_id,
            LLMUsageLog.created_at >= start,
            LLMUsageLog.created_at < end,
        )
        .group_by(day_expr)
        .order_by(day_expr)
    )
    rows = (await db.execute(stmt)).all()
    by_day: dict[date, tuple[int, int, int, Decimal]] = {}
    for r in rows:
        d = r.day.date() if isinstance(r.day, datetime) else r.day
        by_day[d] = (
            int(r.billable or 0),
            int(r.cache_write or 0),
            int(r.cache_read or 0),
            Decimal(str(r.usd or 0)),
        )

    days_in_month = calendar.monthrange(year, month)[1]
    out: list[DailyCostRow] = []
    for d in range(1, days_in_month + 1):
        day = date(year, month, d)
        billable, cache_w, cache_r, usd = by_day.get(day, (0, 0, 0, Decimal("0")))
        out.append(
            DailyCostRow(
                day=day,
                cost_eur=usd_to_eur(usd),
                billable_tokens=billable,
                cache_write_tokens=cache_w,
                cache_read_tokens=cache_r,
            )
        )
    return out


async def cache_hit_pct_for_tenant_agent_loop_tool(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    year: int,
    month: int,
) -> float | None:
    """Ratio cache_read / (cache_read + input_tokens) sur le contexte agent_loop_tool.

    C'est l'indicateur clé de santé du cache prompt : sur les appels qui
    suivent un appel d'outil, on devrait être à >70 %. En dessous, le
    cache prompt ne fonctionne plus (tool_result trop gros, cache_control
    mal placé, ou prompt qui change entre tours).

    Renvoie None si aucun appel agent_loop_tool sur le mois.
    """
    start, end = _month_bounds(year, month)
    stmt = select(
        func.coalesce(func.sum(LLMUsageLog.input_tokens), 0).label("inp"),
        func.coalesce(func.sum(LLMUsageLog.cache_read_input_tokens), 0).label("cache"),
    ).where(
        LLMUsageLog.tenant_id == tenant_id,
        LLMUsageLog.context == "agent_loop_tool",
        LLMUsageLog.created_at >= start,
        LLMUsageLog.created_at < end,
    )
    row = (await db.execute(stmt)).one()
    inp = int(row.inp or 0)
    cache = int(row.cache or 0)
    denom = inp + cache
    if denom == 0:
        return None
    return round(cache / denom * 100, 1)


async def monthly_costs_for_tenant(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    n_months: int = 12,
) -> list[MonthCell]:
    """Coût mensuel pour un tenant sur les n_months derniers mois (du plus ancien au plus récent)."""
    today = datetime.now(MONTREAL).date()
    pairs: list[tuple[int, int]] = []
    y, m = today.year, today.month
    for _ in range(n_months):
        pairs.append((y, m))
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    pairs.reverse()

    earliest_year, earliest_month = pairs[0]
    start, _ = _month_bounds(earliest_year, earliest_month)

    created_local = func.timezone(_MONTREAL_TZ_NAME, LLMUsageLog.created_at)
    year_expr = func.extract("year", created_local)
    month_expr = func.extract("month", created_local)

    stmt = (
        select(
            year_expr.label("y"),
            month_expr.label("m"),
            _billable_tokens_expr().label("billable"),
            _cache_write_tokens_expr().label("cache_write"),
            _cache_read_tokens_expr().label("cache_read"),
            func.coalesce(func.sum(LLMUsageLog.cost_usd), 0).label("usd"),
        )
        .where(
            LLMUsageLog.tenant_id == tenant_id,
            LLMUsageLog.created_at >= start,
        )
        .group_by(year_expr, month_expr)
    )
    rows = (await db.execute(stmt)).all()
    by_pair = {
        (int(r.y), int(r.m)): (
            int(r.billable or 0),
            int(r.cache_write or 0),
            int(r.cache_read or 0),
            Decimal(str(r.usd or 0)),
        )
        for r in rows
    }

    return [
        MonthCell(
            year=y,
            month=m,
            billable_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[0],
            cache_write_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[1],
            cache_read_tokens=by_pair.get((y, m), (0, 0, 0, Decimal("0")))[2],
            cost_eur=usd_to_eur(by_pair.get((y, m), (0, 0, 0, Decimal("0")))[3]),
        )
        for y, m in pairs
    ]


def previous_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


# Helpers used directly by the routes.


def current_month() -> tuple[int, int]:
    today = datetime.now(MONTREAL).date()
    return today.year, today.month


_FR_MONTHS = [
    "",
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]


def fr_month_label(year: int, month: int) -> str:
    return f"{_FR_MONTHS[month]} {year}"


def fr_eur(amount: Decimal | float | int) -> str:
    """Format `amount` (en €) avec 2 décimales, séparateur français."""
    d = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    abs_str = f"{abs(d):,.2f}"
    # 1,234.56 -> 1 234,56
    int_part, frac = abs_str.split(".")
    int_part = int_part.replace(",", " ")
    return f"{sign}{int_part},{frac} €"


def humanize_tokens(n: int) -> str:
    """Format des chiffres de tokens : 12_345 → '12 345', 1_234_567 → '1,23 M'."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} M".replace(".", ",")
    if n >= 10_000:
        return f"{n // 1000} k"
    s = f"{n:,}".replace(",", " ")
    return s


def variation_label(current: Decimal, previous: Decimal) -> str | None:
    """Retourne un label genre '+12,4 %' ou '-3,1 %', ou None si previous=0."""
    if previous == 0:
        return None
    delta = ((current - previous) / previous) * Decimal("100")
    sign = "+" if delta >= 0 else ""
    return f"{sign}{delta:.1f} %".replace(".", ",")


# Exposed alias kept for API symmetry — date arithmetic helper.
__all__ = [
    "DailyCostRow",
    "MonthCell",
    "TenantCostRow",
    "cache_hit_pct_for_tenant_agent_loop_tool",
    "cost_per_tenant_for_month",
    "current_month",
    "daily_costs_for_tenant",
    "fr_eur",
    "fr_month_label",
    "humanize_tokens",
    "monthly_costs",
    "monthly_costs_for_tenant",
    "previous_month",
    "total_cost_eur_for_month",
    "total_cost_eur_for_month_for_tenant",
    "usd_to_eur",
    "variation_label",
]


# Mark unused-import-aware tools that timedelta is intentional in case future
# helpers need it (kept for forward compat); reference avoids lint.
_ = timedelta
