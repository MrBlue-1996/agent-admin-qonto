"""Listing des factures pour le dashboard — requête + filtres + statut « retard ».

Une facture `unpaid` dont la `due_date` est strictement passée (today > due_date)
est considérée « en retard ». Le statut « retard » n'est pas stocké : il est
calculé à la volée à partir de `status` + `due_date` + date du jour.
"""

import uuid
from dataclasses import dataclass
from datetime import date as date_type

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.dashboard.kpis import VALID_STATUSES
from src.models.dashboard import ClientSnapshot, InvoiceSnapshot, QuoteSnapshot

# Valeurs acceptées pour le filtre `status` du tableau factures.
ALLOWED_STATUS_FILTERS = ("all", "unpaid", "paid", "overdue")


@dataclass
class InvoiceRow:
    """Une ligne du tableau factures, prête pour l'affichage."""

    invoice: InvoiceSnapshot
    client_name: str | None
    quote_number: str | None
    quote_url: str | None
    is_overdue: bool


def is_overdue(status: str | None, due_date: date_type | None, today: date_type) -> bool:
    """True si la facture est `unpaid` ET due_date < today.

    Une facture due aujourd'hui n'est pas encore en retard ; elle le devient
    le lendemain (J+1 après l'échéance).
    """
    return status == "unpaid" and due_date is not None and due_date < today


async def list_invoices(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    *,
    status: str = "all",
    client_qonto_id: str | None = None,
    search: str | None = None,
    offset: int = 0,
    limit: int = 50,
    today: date_type | None = None,
) -> list[InvoiceRow]:
    """Liste paginée des factures du tenant, avec joins client + devis.

    `status` ∈ ALLOWED_STATUS_FILTERS. Toute autre valeur retombe sur "all".
    `search` matche n° facture, n° devis joint et nom client (ILIKE).
    """
    today = today or date_type.today()
    quote_alias = aliased(QuoteSnapshot)

    stmt = (
        select(
            InvoiceSnapshot,
            ClientSnapshot.name.label("client_name"),
            quote_alias.qonto_number.label("quote_number"),
            quote_alias.quote_url.label("quote_url"),
        )
        .outerjoin(
            ClientSnapshot,
            (ClientSnapshot.tenant_id == InvoiceSnapshot.tenant_id)
            & (ClientSnapshot.qonto_id == InvoiceSnapshot.client_qonto_id),
        )
        .outerjoin(
            quote_alias,
            (quote_alias.tenant_id == InvoiceSnapshot.tenant_id)
            & (quote_alias.qonto_id == InvoiceSnapshot.qonto_quote_id),
        )
        .where(
            InvoiceSnapshot.tenant_id == tenant_uuid,
            InvoiceSnapshot.status.in_(VALID_STATUSES),
        )
    )

    # Sous-filtre statut.
    if status == "unpaid":
        # Impayé strict = unpaid mais pas (encore) en retard.
        stmt = stmt.where(
            InvoiceSnapshot.status == "unpaid",
            or_(
                InvoiceSnapshot.due_date.is_(None),
                InvoiceSnapshot.due_date >= today,
            ),
        )
    elif status == "paid":
        stmt = stmt.where(InvoiceSnapshot.status == "paid")
    elif status == "overdue":
        stmt = stmt.where(
            InvoiceSnapshot.status == "unpaid",
            InvoiceSnapshot.due_date.is_not(None),
            InvoiceSnapshot.due_date < today,
        )
    # else "all" → on garde le filtre VALID_STATUSES déjà appliqué.

    if client_qonto_id:
        stmt = stmt.where(InvoiceSnapshot.client_qonto_id == client_qonto_id)

    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                InvoiceSnapshot.qonto_number.ilike(pattern),
                ClientSnapshot.name.ilike(pattern),
                quote_alias.qonto_number.ilike(pattern),
            )
        )

    stmt = (
        stmt.order_by(InvoiceSnapshot.issue_date.desc(), InvoiceSnapshot.id.desc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 200)))
    )

    rows = (await db.execute(stmt)).all()
    return [
        InvoiceRow(
            invoice=row.InvoiceSnapshot,
            client_name=row.client_name,
            quote_number=row.quote_number,
            quote_url=row.quote_url,
            is_overdue=is_overdue(row.InvoiceSnapshot.status, row.InvoiceSnapshot.due_date, today),
        )
        for row in rows
    ]


async def list_clients_for_filter(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
) -> list[tuple[str, str]]:
    """Liste (qonto_id, name) des clients qui ont au moins une facture valide.

    Sert au dropdown du filtre client. Trié par nom.
    """
    sub = (
        select(InvoiceSnapshot.client_qonto_id)
        .where(
            InvoiceSnapshot.tenant_id == tenant_uuid,
            InvoiceSnapshot.status.in_(VALID_STATUSES),
            InvoiceSnapshot.client_qonto_id.is_not(None),
        )
        .distinct()
    )
    stmt = (
        select(ClientSnapshot.qonto_id, ClientSnapshot.name)
        .where(
            ClientSnapshot.tenant_id == tenant_uuid,
            ClientSnapshot.qonto_id.in_(sub),
        )
        .order_by(ClientSnapshot.name)
    )
    rows = (await db.execute(stmt)).all()
    return [(row.qonto_id, row.name) for row in rows]
