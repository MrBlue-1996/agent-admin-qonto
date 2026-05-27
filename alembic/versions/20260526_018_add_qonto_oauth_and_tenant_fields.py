"""Add Qonto OAuth tables + tenant web-first fields.

Tables qonto_oauth_tokens (tokens chiffrés, 1 par tenant) et qonto_oauth_states
(anti-rejeu du callback OAuth). Champs identité web-first sur tenants. Rend
users.telegram_user_id nullable (un tenant peut exister sans Telegram).

Revision ID: 018
Revises: 017
"""

import sqlalchemy as sa

from alembic import op

revision: str = "018"
down_revision: str | None = "017"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    # --- Identité web-first sur tenants ---
    op.add_column("tenants", sa.Column("email", sa.String(255), nullable=True))
    op.add_column("tenants", sa.Column("company", sa.String(255), nullable=True))
    op.add_column("tenants", sa.Column("nom", sa.String(255), nullable=True))
    op.add_column("tenants", sa.Column("prenom", sa.String(255), nullable=True))
    op.add_column("tenants", sa.Column("telephone", sa.String(50), nullable=True))
    op.add_column("tenants", sa.Column("adresse", sa.Text(), nullable=True))
    op.create_index("ix_tenants_email", "tenants", ["email"], unique=True)

    # --- telegram_user_id devient nullable ---
    op.alter_column("users", "telegram_user_id", existing_type=sa.BigInteger(), nullable=True)

    # --- Tokens OAuth chiffrés (1 ligne par tenant) ---
    op.create_table(
        "qonto_oauth_tokens",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "tenant_id",
            sa.UUID(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("access_token_encrypted", sa.Text(), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=False),
        sa.Column("access_token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refresh_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("qonto_subject", sa.String(255), nullable=True),
        sa.Column("scope", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_qonto_oauth_tokens_tenant_id", "qonto_oauth_tokens", ["tenant_id"], unique=True)
    op.create_index("ix_qonto_oauth_tokens_qonto_subject", "qonto_oauth_tokens", ["qonto_subject"])

    # --- States OAuth (anti-rejeu du callback) ---
    op.create_table(
        "qonto_oauth_states",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "tenant_id",
            sa.UUID(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_qonto_oauth_states_state_hash", "qonto_oauth_states", ["state_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_qonto_oauth_states_state_hash", table_name="qonto_oauth_states")
    op.drop_table("qonto_oauth_states")
    op.drop_index("ix_qonto_oauth_tokens_qonto_subject", table_name="qonto_oauth_tokens")
    op.drop_index("ix_qonto_oauth_tokens_tenant_id", table_name="qonto_oauth_tokens")
    op.drop_table("qonto_oauth_tokens")
    op.alter_column("users", "telegram_user_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_index("ix_tenants_email", table_name="tenants")
    op.drop_column("tenants", "adresse")
    op.drop_column("tenants", "telephone")
    op.drop_column("tenants", "prenom")
    op.drop_column("tenants", "nom")
    op.drop_column("tenants", "company")
    op.drop_column("tenants", "email")
