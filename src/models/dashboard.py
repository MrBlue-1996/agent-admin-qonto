"""Dashboard models — auth (sessions + magic links) + snapshots Qonto."""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.models.tenant import Base


class DashboardMagicLink(Base):
    __tablename__ = "dashboard_magic_links"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class DashboardSession(Base):
    __tablename__ = "dashboard_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    cookie_token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class InvoiceSnapshot(Base):
    """Copie locale d'une facture Qonto. Source de vérité pour le dashboard.

    Resynchronisée :
      - à chaque action du bot qui modifie la facture (push immédiat)
      - à l'ouverture du dashboard (resync léger en background)
      - tous les jours à 6h (resync complet)
      - à la demande via le bouton "Rafraîchir"
    """

    __tablename__ = "invoice_snapshots"
    __table_args__ = (Index("ix_invoice_snapshots_tenant_status_issue", "tenant_id", "status", "issue_date"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    qonto_id: Mapped[str] = mapped_column(String(64))
    qonto_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    qonto_quote_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_qonto_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    paid_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount_ht_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_ttc_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    status: Mapped[str] = mapped_column(String(20))
    invoice_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class QuoteSnapshot(Base):
    """Copie locale d'un devis Qonto. Sert au calcul du taux de conversion.

    Statuts Qonto : `pending`, `accepted`, `declined`, `expired`, `draft`,
    `validated`. Le devis converti en facture pointe sur l'`id` Qonto via
    `converted_invoice_qonto_id` (rempli quand on retrouve la facture issue).
    """

    __tablename__ = "quote_snapshots"
    __table_args__ = (Index("ix_quote_snapshots_tenant_status_issue", "tenant_id", "status", "issue_date"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    qonto_id: Mapped[str] = mapped_column(String(64))
    qonto_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_qonto_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount_ht_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    amount_ttc_cents: Mapped[int] = mapped_column(BigInteger, default=0)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    status: Mapped[str] = mapped_column(String(20))
    converted_invoice_qonto_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quote_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    header: Mapped[str | None] = mapped_column(Text, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class ClientSnapshot(Base):
    """Copie locale d'un client Qonto — juste assez pour afficher le nom dans le dashboard."""

    __tablename__ = "client_snapshots"
    __table_args__ = (Index("ix_client_snapshots_tenant_qonto", "tenant_id", "qonto_id"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    qonto_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class DashboardSyncState(Base):
    """État de synchronisation par tenant. Une ligne par tenant.

    Permet d'afficher le badge "Données à jour le 08/05 14:32" et de savoir
    quand le dernier sync complet a eu lieu (cron quotidien à 6h).
    """

    __tablename__ = "dashboard_sync_state"

    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    last_full_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_full_sync_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class DashboardSettings(Base):
    """Paramètres du dashboard saisis par le freelance.

    Pour l'instant : juste l'objectif annuel/mensuel de CA. Une ligne par tenant.
    """

    __tablename__ = "dashboard_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    # "annual" → un seul chiffre annuel, divisé par 12 pour la ligne du graphique.
    # "monthly" → 12 valeurs mensuelles indépendantes (champ `objective_monthly_cents`).
    objective_mode: Mapped[str] = mapped_column(String(10), default="annual")
    objective_annual_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Map { "1": 500000, "2": 600000, ... "12": 700000 } — clés en str pour cohérence JSON.
    objective_monthly_cents: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )


class MonthlyRecapSent(Base):
    """Trace des récaps mensuels déjà envoyés. Empêche d'envoyer 2 fois le récap
    de mai 2026, même si la boucle re-passe dans la fenêtre 18h-20h.

    `skipped=True` quand le mois est inactif (zéro CA / zéro devis / zéro
    facture) — on enregistre quand même pour ne pas recalculer toutes les 30 min.
    """

    __tablename__ = "monthly_recaps_sent"
    __table_args__ = (UniqueConstraint("tenant_id", "year", "month", name="uq_monthly_recap_tenant_month"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )
    skipped: Mapped[bool] = mapped_column(Boolean, default=False)
