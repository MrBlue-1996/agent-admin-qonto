"""Add telegram_link_codes table.

Code de liaison à usage unique reliant un compte web (Tenant+User) à un chat
Telegram via `t.me/<bot>?start=<code>`. Calqué sur dashboard_magic_links.

Revision ID: 019
Revises: 018
"""

import sqlalchemy as sa

from alembic import op

revision: str = "019"
down_revision: str | None = "018"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "telegram_link_codes",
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
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_telegram_link_codes_code_hash", "telegram_link_codes", ["code_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_telegram_link_codes_code_hash", table_name="telegram_link_codes")
    op.drop_table("telegram_link_codes")
