"""Calculs des KPIs du dashboard.

Pour la tranche 1b on n'expose que le CA YTD (HT). Les autres KPIs (panier
moyen, taux de conversion, Δ vs N-1) arriveront dans la tranche 3.
"""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.dashboard import InvoiceSnapshot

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


def cents_to_eur(cents: int) -> str:
    """Formate des cents en chaîne lisible avec espaces fines (ex : '12 340 €')."""
    eur = cents // 100
    # Espace insécable fine entre les groupes de 3 chiffres.
    formatted = f"{eur:,}".replace(",", " ")
    return f"{formatted} €"
