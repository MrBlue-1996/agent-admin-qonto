"""Calculs des KPIs du dashboard."""

import uuid
from datetime import date

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.dashboard import DashboardSettings, InvoiceSnapshot

# Statuts de factures qui comptent comme "valides" et entrent dans le CA :
# unpaid (envoyée pas encore payée) + paid (payée). On exclut draft + canceled.
VALID_STATUSES = ("unpaid", "paid")


async def calc_ca_ytd_cents(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    today: date | None = None,
) -> int:
    """CA HT cumulé depuis le 1er janvier de l'année courante, en cents.

    Compte les factures émises dans l'année courante avec un statut "valide"
    (unpaid ou paid). Les brouillons et annulées ne comptent pas.
    """
    today = today or date.today()
    year_start = date(today.year, 1, 1)

    stmt = select(func.coalesce(func.sum(InvoiceSnapshot.amount_ht_cents), 0)).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.status.in_(VALID_STATUSES),
        InvoiceSnapshot.issue_date >= year_start,
        InvoiceSnapshot.issue_date <= today,
    )
    result = await db.execute(stmt)
    return int(result.scalar() or 0)


async def calc_monthly_ca_cents(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    year: int,
) -> list[int]:
    """CA HT par mois pour une année donnée — retourne 12 valeurs (jan..déc) en cents.

    Mois sans facture = 0. Inclut les factures `unpaid` et `paid`.
    """
    month_col = extract("month", InvoiceSnapshot.issue_date).label("month")
    stmt = (
        select(month_col, func.coalesce(func.sum(InvoiceSnapshot.amount_ht_cents), 0).label("total"))
        .where(
            InvoiceSnapshot.tenant_id == tenant_uuid,
            InvoiceSnapshot.status.in_(VALID_STATUSES),
            extract("year", InvoiceSnapshot.issue_date) == year,
        )
        .group_by(month_col)
    )
    result = await db.execute(stmt)
    by_month = {int(row.month): int(row.total) for row in result.all() if row.month is not None}
    return [by_month.get(m, 0) for m in range(1, 13)]


def monthly_objective_cents(settings: DashboardSettings | None) -> list[int] | None:
    """Convertit l'objectif (annuel ou mensuel) en 12 valeurs mensuelles en cents.

    Retourne None si aucun objectif n'est défini.
    """
    if settings is None:
        return None
    if settings.objective_mode == "annual":
        if settings.objective_annual_cents is None:
            return None
        per_month = settings.objective_annual_cents // 12
        return [per_month] * 12
    if settings.objective_mode == "monthly":
        if not settings.objective_monthly_cents:
            return None
        # Les clés sont des str ("1".."12") pour cohérence JSON.
        return [int(settings.objective_monthly_cents.get(str(m), 0) or 0) for m in range(1, 13)]
    return None


def annual_objective_cents(settings: DashboardSettings | None) -> int | None:
    """Total annuel de l'objectif. Pour le KPI 'CA vs objectif'."""
    monthly = monthly_objective_cents(settings)
    if monthly is None:
        return None
    return sum(monthly)


def cents_to_eur(cents: int) -> str:
    """Formate des cents en chaîne lisible avec espaces fines (ex : '12 340 €')."""
    eur = cents // 100
    # Espace insécable fine entre les groupes de 3 chiffres.
    formatted = f"{eur:,}".replace(",", " ")
    return f"{formatted} €"
