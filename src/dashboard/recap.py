"""Récap mensuel — calcul + formatage + envoi Telegram.

Le pipeline (orchestré par `monthly_recap_loop` dans cron.py) :
  1. à J-1 fin de mois entre 18h-20h Paris,
  2. pour chaque tenant `active`,
  3. si pas déjà envoyé pour ce (tenant, year, month) → calculer + envoyer + marquer,
  4. si mois inactif (zéro CA / zéro devis / zéro facture) → marquer skipped, ne rien envoyer.

Le format du message reproduit fidèlement l'exemple du plan :
  Récap de mai 2026
  - CA encaissé : 6 800 € (vs mai 2025 : 5 200 €, +31%)
  - Devis envoyés : 4 (2 en attente)
  - Factures payées : 3
  - CA YTD : 42 100 € (70% de ton objectif annuel)

  ⚠️ Facture FAC-018 KSA en retard depuis 12 jours
  → Voir le dashboard [lien]
"""

import calendar
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.dashboard.kpis import VALID_STATUSES, annual_objective_cents, calc_ca_ytd_cents
from src.db import async_session_factory
from src.models.dashboard import (
    ClientSnapshot,
    DashboardSettings,
    InvoiceSnapshot,
    MonthlyRecapSent,
    QuoteSnapshot,
)
from src.models.tenant import Tenant, User

logger = logging.getLogger(__name__)

_FRENCH_MONTHS = (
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
)
_DEFAULT_DASHBOARD_URL = "https://dashboard.bot.yannick.tech"


@dataclass
class OverdueLine:
    number: str
    client_name: str
    days_overdue: int


@dataclass
class RecapData:
    """Tous les chiffres prêts à formater. Tous les montants en cents."""

    year: int
    month: int
    ca_encaisse_cents: int
    ca_n_minus_1_cents: int
    delta_pct: int | None  # None si N-1 = 0
    devis_envoyes: int
    devis_en_attente: int
    factures_payees: int
    ca_ytd_cents: int
    objectif_annuel_cents: int | None
    pct_objectif: int | None
    overdues: list[OverdueLine] = field(default_factory=list)


def is_inactive_month(recap: RecapData) -> bool:
    """Mois sans aucune activité — on n'envoie pas le récap (plan)."""
    return recap.ca_encaisse_cents == 0 and recap.devis_envoyes == 0 and recap.factures_payees == 0


def _format_eur_cents(cents: int) -> str:
    eur = cents // 100
    formatted = f"{eur:,}".replace(",", " ")
    return f"{formatted} €"


def format_recap_message(recap: RecapData, dashboard_url: str) -> str:
    """Formate le récap en message Telegram (texte simple, pas de Markdown
    spécial — Telegram l'affiche tel quel).
    """
    month_name = _FRENCH_MONTHS[recap.month]
    lines: list[str] = [f"Récap de {month_name} {recap.year}", ""]

    ca_line = f"- CA encaissé : {_format_eur_cents(recap.ca_encaisse_cents)}"
    if recap.delta_pct is not None:
        sign = "+" if recap.delta_pct >= 0 else ""
        prev_label = f"{month_name} {recap.year - 1}"
        ca_line += f" (vs {prev_label} : {_format_eur_cents(recap.ca_n_minus_1_cents)}, {sign}{recap.delta_pct}%)"
    lines.append(ca_line)

    devis_line = f"- Devis envoyés : {recap.devis_envoyes}"
    if recap.devis_en_attente > 0:
        devis_line += f" ({recap.devis_en_attente} en attente)"
    lines.append(devis_line)

    lines.append(f"- Factures payées : {recap.factures_payees}")

    ytd_line = f"- CA YTD : {_format_eur_cents(recap.ca_ytd_cents)}"
    if recap.pct_objectif is not None:
        ytd_line += f" ({recap.pct_objectif}% de ton objectif annuel)"
    lines.append(ytd_line)

    if recap.overdues:
        lines.append("")
        # On affiche jusqu'à 3 retards pour pas spammer.
        for ov in recap.overdues[:3]:
            lines.append(f"⚠️ Facture {ov.number} {ov.client_name} en retard depuis {ov.days_overdue} jours")

    lines.extend(["", f"→ Voir le dashboard : {dashboard_url}"])
    return "\n".join(lines)


async def compute_recap(
    db: AsyncSession,
    tenant_uuid: uuid.UUID,
    year: int,
    month: int,
    today: date,
) -> RecapData:
    """Calcule tous les chiffres pour un (tenant, year, month) donné."""
    last_day = calendar.monthrange(year, month)[1]
    month_start = date(year, month, 1)
    month_end = date(year, month, last_day)

    # CA encaissé = somme HT des factures `paid` du mois (issue_date dans le mois).
    ca_encaisse_stmt = select(func.coalesce(func.sum(InvoiceSnapshot.amount_ht_cents), 0)).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.status == "paid",
        InvoiceSnapshot.issue_date >= month_start,
        InvoiceSnapshot.issue_date <= month_end,
    )
    ca_encaisse_cents = int((await db.execute(ca_encaisse_stmt)).scalar() or 0)

    # Même mois N-1.
    last_day_prev = calendar.monthrange(year - 1, month)[1]
    n1_start = date(year - 1, month, 1)
    n1_end = date(year - 1, month, last_day_prev)
    ca_n1_stmt = select(func.coalesce(func.sum(InvoiceSnapshot.amount_ht_cents), 0)).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.status == "paid",
        InvoiceSnapshot.issue_date >= n1_start,
        InvoiceSnapshot.issue_date <= n1_end,
    )
    ca_n_minus_1_cents = int((await db.execute(ca_n1_stmt)).scalar() or 0)

    delta_pct: int | None = None
    if ca_n_minus_1_cents > 0:
        delta_pct = round((ca_encaisse_cents - ca_n_minus_1_cents) * 100 / ca_n_minus_1_cents)

    # Devis envoyés du mois (status != draft).
    devis_envoyes_stmt = select(func.count()).where(
        QuoteSnapshot.tenant_id == tenant_uuid,
        QuoteSnapshot.status != "draft",
        QuoteSnapshot.issue_date >= month_start,
        QuoteSnapshot.issue_date <= month_end,
    )
    devis_envoyes = int((await db.execute(devis_envoyes_stmt)).scalar() or 0)

    # Devis en attente du mois (pending = envoyé mais pas encore accepté/refusé).
    devis_pending_stmt = select(func.count()).where(
        QuoteSnapshot.tenant_id == tenant_uuid,
        QuoteSnapshot.status == "pending",
        QuoteSnapshot.issue_date >= month_start,
        QuoteSnapshot.issue_date <= month_end,
    )
    devis_en_attente = int((await db.execute(devis_pending_stmt)).scalar() or 0)

    # Factures payées du mois (count, pas sum).
    factures_payees_stmt = select(func.count()).where(
        InvoiceSnapshot.tenant_id == tenant_uuid,
        InvoiceSnapshot.status == "paid",
        InvoiceSnapshot.issue_date >= month_start,
        InvoiceSnapshot.issue_date <= month_end,
    )
    factures_payees = int((await db.execute(factures_payees_stmt)).scalar() or 0)

    # CA YTD au jour J.
    ca_ytd_cents = await calc_ca_ytd_cents(db, tenant_uuid, today=today)

    settings_obj = await db.get(DashboardSettings, tenant_uuid)
    objectif = annual_objective_cents(settings_obj)
    pct_objectif = round(100 * ca_ytd_cents / objectif) if (objectif and objectif > 0) else None

    # Top 3 factures en retard à ce jour (unpaid + due_date < today), avec nom client joint.
    overdue_stmt = (
        select(
            InvoiceSnapshot.qonto_number,
            InvoiceSnapshot.due_date,
            ClientSnapshot.name.label("client_name"),
        )
        .outerjoin(
            ClientSnapshot,
            (ClientSnapshot.tenant_id == InvoiceSnapshot.tenant_id)
            & (ClientSnapshot.qonto_id == InvoiceSnapshot.client_qonto_id),
        )
        .where(
            InvoiceSnapshot.tenant_id == tenant_uuid,
            InvoiceSnapshot.status.in_(VALID_STATUSES),
            InvoiceSnapshot.status == "unpaid",
            InvoiceSnapshot.due_date.is_not(None),
            InvoiceSnapshot.due_date < today,
        )
        .order_by(InvoiceSnapshot.due_date.asc())
        .limit(3)
    )
    overdue_rows = (await db.execute(overdue_stmt)).all()
    overdues = [
        OverdueLine(
            number=row.qonto_number or "—",
            client_name=row.client_name or "—",
            days_overdue=(today - row.due_date).days,
        )
        for row in overdue_rows
    ]

    return RecapData(
        year=year,
        month=month,
        ca_encaisse_cents=ca_encaisse_cents,
        ca_n_minus_1_cents=ca_n_minus_1_cents,
        delta_pct=delta_pct,
        devis_envoyes=devis_envoyes,
        devis_en_attente=devis_en_attente,
        factures_payees=factures_payees,
        ca_ytd_cents=ca_ytd_cents,
        objectif_annuel_cents=objectif,
        pct_objectif=pct_objectif,
        overdues=overdues,
    )


async def _send_to_telegram_user(telegram_user_id: int, text: str) -> bool:
    """Envoie un message Telegram. Retourne True si OK, False si problème.

    On accède à `bot_app` lazily pour éviter les imports circulaires.
    """
    from src.main import bot_app

    if bot_app is None:
        logger.warning("monthly recap: bot_app not initialized — cannot send")
        return False
    try:
        await bot_app.bot.send_message(chat_id=telegram_user_id, text=text)
        return True
    except Exception:
        logger.exception("monthly recap: failed to send to telegram_user_id=%s", telegram_user_id)
        return False


async def _list_active_tenants_with_users(db: AsyncSession) -> list[tuple[Tenant, list[User]]]:
    """Pour chaque tenant `active`, retourne (tenant, [users]).

    Un tenant a typiquement 1 user (le freelance). On envoie à tous les users
    rattachés au cas où il y en a plusieurs.
    """
    tenants = (await db.execute(select(Tenant).where(Tenant.onboarding_step == "active"))).scalars().all()
    result: list[tuple[Tenant, list[User]]] = []
    for tenant in tenants:
        users = (await db.execute(select(User).where(User.tenant_id == tenant.id))).scalars().all()
        if users:
            result.append((tenant, list(users)))
    return result


async def send_monthly_recaps_if_due(now_montreal: datetime) -> None:
    """Pour chaque tenant actif : vérifie si un récap doit être envoyé pour le
    mois en cours, le calcule, l'envoie, et trace l'envoi.

    Idempotent grâce à `MonthlyRecapSent` (UNIQUE par tenant + year + month).
    """
    year = now_montreal.year
    month = now_montreal.month
    today = now_montreal.date()
    dashboard_url = settings.dashboard_base_url or _DEFAULT_DASHBOARD_URL

    async with async_session_factory() as session:
        tenants_users = await _list_active_tenants_with_users(session)

    logger.info("monthly recap: %d active tenant(s) to check for %d-%02d", len(tenants_users), year, month)

    for tenant, users in tenants_users:
        # Une session par tenant — comme ça une erreur sur un tenant ne casse rien
        # pour les autres.
        async with async_session_factory() as session:
            already = (
                await session.execute(
                    select(MonthlyRecapSent).where(
                        MonthlyRecapSent.tenant_id == tenant.id,
                        MonthlyRecapSent.year == year,
                        MonthlyRecapSent.month == month,
                    )
                )
            ).scalar_one_or_none()
            if already is not None:
                continue

            try:
                recap = await compute_recap(session, tenant.id, year, month, today)
            except Exception:
                logger.exception("monthly recap: compute failed for tenant=%s", tenant.id)
                continue

            if is_inactive_month(recap):
                logger.info("monthly recap: skipping inactive month for tenant=%s", tenant.id)
                session.add(
                    MonthlyRecapSent(
                        tenant_id=tenant.id,
                        year=year,
                        month=month,
                        sent_at=datetime.now(UTC),
                        skipped=True,
                    )
                )
                await session.commit()
                continue

            message = format_recap_message(recap, dashboard_url)
            sent_to_at_least_one = False
            for user in users:
                if await _send_to_telegram_user(user.telegram_user_id, message):
                    sent_to_at_least_one = True

            # On ne marque sent QUE si au moins un utilisateur a reçu le message.
            # Sinon on laissera la prochaine itération du loop réessayer.
            if sent_to_at_least_one:
                session.add(
                    MonthlyRecapSent(
                        tenant_id=tenant.id,
                        year=year,
                        month=month,
                        sent_at=datetime.now(UTC),
                        skipped=False,
                    )
                )
                await session.commit()
            else:
                logger.warning(
                    "monthly recap: no user received the message for tenant=%s — will retry next loop",
                    tenant.id,
                )
