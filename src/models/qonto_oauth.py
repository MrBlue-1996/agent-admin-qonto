"""Modèles OAuth Qonto — tokens chiffrés par tenant + states anti-rejeu."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.tenant import Base


class QontoOAuthToken(Base):
    """Tokens OAuth d'un tenant, chiffrés au repos (Fernet).

    Une ligne par tenant (tenant_id unique). access_token ~1 h, refresh_token
    ~90 j rotatif à usage unique : chaque refresh remplace l'ancien refresh.
    `qonto_subject` identifie le compte Qonto de façon stable pour le login de
    retour (« Se connecter avec Qonto »). On ne stocke jamais de token en clair.
    """

    __tablename__ = "qonto_oauth_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), unique=True, index=True
    )
    access_token_encrypted: Mapped[str] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str] = mapped_column(Text)
    access_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    qonto_subject: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    scope: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )


class QontoOAuthState(Base):
    """State OAuth anti-CSRF / anti-rejeu (calqué sur DashboardMagicLink).

    Créé à l'étape /oauth/qonto/start, consommé une seule fois au callback.
    `user_id` nullable : un tenant peut exister sans User Telegram (web-first).
    """

    __tablename__ = "qonto_oauth_states"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
