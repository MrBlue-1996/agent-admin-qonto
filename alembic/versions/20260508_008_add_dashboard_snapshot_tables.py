"""Add dashboard snapshot tables (invoices, clients, sync state).

Revision ID: 008
Revises: 007
"""

import sqlalchemy as sa

from alembic import op

revision: str = "008"
down_revision: str | None = "007"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "invoice_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("qonto_id", sa.String(length=64), nullable=False),
        sa.Column("qonto_number", sa.String(length=64), nullable=True),
        sa.Column("qonto_quote_id", sa.String(length=64), nullable=True),
        sa.Column("client_qonto_id", sa.String(length=64), nullable=True),
        sa.Column("issue_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("paid_at", sa.Date(), nullable=True),
        sa.Column("amount_ht_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("amount_ttc_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invoice_snapshots_tenant_id", "invoice_snapshots", ["tenant_id"])
    op.create_index(
        "ix_invoice_snapshots_tenant_status_issue",
        "invoice_snapshots",
        ["tenant_id", "status", "issue_date"],
    )

    op.create_table(
        "client_snapshots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("qonto_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_client_snapshots_tenant_id", "client_snapshots", ["tenant_id"])
    op.create_index("ix_client_snapshots_tenant_qonto", "client_snapshots", ["tenant_id", "qonto_id"])

    op.create_table(
        "dashboard_sync_state",
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("last_full_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_full_sync_error", sa.String(length=500), nullable=True),
        sa.PrimaryKeyConstraint("tenant_id"),
    )


def downgrade() -> None:
    op.drop_table("dashboard_sync_state")
    op.drop_index("ix_client_snapshots_tenant_qonto", table_name="client_snapshots")
    op.drop_index("ix_client_snapshots_tenant_id", table_name="client_snapshots")
    op.drop_table("client_snapshots")
    op.drop_index("ix_invoice_snapshots_tenant_status_issue", table_name="invoice_snapshots")
    op.drop_index("ix_invoice_snapshots_tenant_id", table_name="invoice_snapshots")
    op.drop_table("invoice_snapshots")
