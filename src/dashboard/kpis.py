"""Calculs des KPIs du dashboard."""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import case, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.dashboard import ClientSnapshot, DashboardSettings, InvoiceSnapshot, QuoteSnapshot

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


async def calc_panier_moyen_ht_cents(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    today: date | None = None,
) -> int:
    """Panier moyen HT (cents) sur l'année en cours — moyenne des montants HT
    des factures valides (unpaid + paid). Retourne 0 si aucune facture.
    """
    today = today or date.today()
    year_start = date(today.year, 1, 1)
    stmt = select(func.avg(InvoiceSnapshot.amount_ht_cents)).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.status.in_(VALID_STATUSES),
        InvoiceSnapshot.issue_date >= year_start,
        InvoiceSnapshot.issue_date <= today,
    )
    result = await db.execute(stmt)
    avg = result.scalar()
    return int(avg) if avg is not None else 0


async def calc_conversion_rate(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    today: date | None = None,
) -> float | None:
    """Taux de conversion devis → facture sur l'année en cours.

    Définition (verrouillée dans le plan) :
      devis envoyés en période (status != draft) qui ont mené à une facture,
      divisé par tous les devis envoyés (status != draft).

    Un devis est considéré "converti" s'il a un `converted_invoice_qonto_id`
    rempli côté Qonto, OU s'il existe une facture locale dont le
    `qonto_quote_id` correspond.

    Retourne None s'il n'y a aucun devis envoyé (pas de dénominateur).
    """
    today = today or date.today()
    year_start = date(today.year, 1, 1)

    quotes_stmt = (
        select(QuoteSnapshot.qonto_id, QuoteSnapshot.converted_invoice_qonto_id)
        .where(
            QuoteSnapshot.tenant_id == tenant_uuid,
            QuoteSnapshot.status != "draft",
            QuoteSnapshot.issue_date >= year_start,
            QuoteSnapshot.issue_date <= today,
        )
    )
    quotes_rows = (await db.execute(quotes_stmt)).all()
    if not quotes_rows:
        return None

    invoiced_quote_ids_stmt = select(InvoiceSnapshot.qonto_quote_id).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.qonto_quote_id.is_not(None),
    )
    invoiced = {row[0] for row in (await db.execute(invoiced_quote_ids_stmt)).all() if row[0]}

    converted = sum(
        1
        for qonto_id, converted_invoice_id in quotes_rows
        if converted_invoice_id is not None or qonto_id in invoiced
    )
    return converted / len(quotes_rows)


@dataclass
class ClientStats:
    """Stats par client pour la table 'Top clients'. Tous les montants en cents."""

    qonto_id: str
    name: str
    ca_ytd_ht_cents: int
    ca_n_minus_1_ht_cents: int
    panier_moyen_ht_cents: int
    nb_factures_ytd: int
    en_attente_ttc_cents: int


async def calc_per_client_stats(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    today: date | None = None,
) -> list[ClientStats]:
    """Stats agrégées par client. Triées par CA YTD décroissant.

    Joint client_snapshots avec invoice_snapshots. Un client sans facture
    cette année reste affiché si on le voit dans les snapshots (pratique
    pour les nouveaux clients récemment créés mais pas encore facturés).
    """
    today = today or date.today()
    year_start = date(today.year, 1, 1)
    n_minus_1_start = date(today.year - 1, 1, 1)
    n_minus_1_end = date(today.year - 1, 12, 31)

    is_ytd_valid = (InvoiceSnapshot.issue_date >= year_start) & (
        InvoiceSnapshot.status.in_(VALID_STATUSES)
    )
    is_n_minus_1_valid = (
        (InvoiceSnapshot.issue_date >= n_minus_1_start)
        & (InvoiceSnapshot.issue_date <= n_minus_1_end)
        & InvoiceSnapshot.status.in_(VALID_STATUSES)
    )

    ca_ytd_expr = func.coalesce(
        func.sum(case((is_ytd_valid, InvoiceSnapshot.amount_ht_cents), else_=0)),
        0,
    ).label("ca_ytd")
    ca_n_minus_1_expr = func.coalesce(
        func.sum(case((is_n_minus_1_valid, InvoiceSnapshot.amount_ht_cents), else_=0)),
        0,
    ).label("ca_n_minus_1")
    nb_factures_expr = func.coalesce(
        func.sum(case((is_ytd_valid, 1), else_=0)),
        0,
    ).label("nb_factures")
    en_attente_expr = func.coalesce(
        func.sum(
            case(
                ((InvoiceSnapshot.status == "unpaid"), InvoiceSnapshot.amount_ttc_cents),
                else_=0,
            )
        ),
        0,
    ).label("en_attente")

    stmt = (
        select(
            ClientSnapshot.qonto_id,
            ClientSnapshot.name,
            ca_ytd_expr,
            ca_n_minus_1_expr,
            nb_factures_expr,
            en_attente_expr,
        )
        .outerjoin(
            InvoiceSnapshot,
            (InvoiceSnapshot.tenant_id == ClientSnapshot.tenant_id)
            & (InvoiceSnapshot.client_qonto_id == ClientSnapshot.qonto_id),
        )
        .where(ClientSnapshot.tenant_id == tenant_uuid)
        .group_by(ClientSnapshot.qonto_id, ClientSnapshot.name)
        .order_by(ca_ytd_expr.desc())
    )

    rows = (await db.execute(stmt)).all()
    stats: list[ClientStats] = []
    for row in rows:
        nb = int(row.nb_factures or 0)
        ca_ytd = int(row.ca_ytd or 0)
        panier_moyen = ca_ytd // nb if nb > 0 else 0
        stats.append(
            ClientStats(
                qonto_id=row.qonto_id,
                name=row.name,
                ca_ytd_ht_cents=ca_ytd,
                ca_n_minus_1_ht_cents=int(row.ca_n_minus_1 or 0),
                panier_moyen_ht_cents=panier_moyen,
                nb_factures_ytd=nb,
                en_attente_ttc_cents=int(row.en_attente or 0),
            )
        )
    return stats
