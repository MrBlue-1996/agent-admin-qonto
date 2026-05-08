"""Add quote_snapshots table (used to compute conversion rate devis → facture).

Revision ID: 010
Revises: 009
"""

import sqlalchemy as sa

from alembic import op

revision: str = "010"
down_revision: str | None = "009"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "quote_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("qonto_id", sa.String(length=64), nullable=False),
        sa.Column("qonto_number", sa.String(length=64), nullable=True),
        sa.Column("client_qonto_id", sa.String(length=64), nullable=True),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("amount_ht_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("amount_ttc_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("converted_invoice_qonto_id", sa.String(length=64), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_quote_snapshots_tenant_id", "quote_snapshots", ["tenant_id"])
    op.create_index(
        "ix_quote_snapshots_tenant_status_issue",
        "quote_snapshots",
        ["tenant_id", "status", "issue_date"],
    )


def downgrade() -> None:
    op.drop_index("ix_quote_snapshots_tenant_status_issue", table_name="quote_snapshots")
    op.drop_index("ix_quote_snapshots_tenant_id", table_name="quote_snapshots")
    op.drop_table("quote_snapshots")
