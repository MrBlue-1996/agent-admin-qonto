import uuid

from sqlalchemy import BigInteger, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255))
    onboarding_step: Mapped[str] = mapped_column(String(30), default="new", server_default="new")
    # Identité web-first (renseignée au signup). Nullable pour les tenants
    # créés avant la migration OAuth ; le signup web impose email/société/nom/prénom.
    email: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nom: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prenom: Mapped[str | None] = mapped_column(String(255), nullable=True)
    telephone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    adresse: Mapped[str | None] = mapped_column(Text, nullable=True)

    users: Mapped[list["User"]] = relationship("User", back_populates="tenant")


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Nullable : un tenant web-first peut exister avant d'avoir lié son Telegram.
    telegram_user_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, index=True, nullable=True)
    first_name: Mapped[str] = mapped_column(String(255))
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"))

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")
