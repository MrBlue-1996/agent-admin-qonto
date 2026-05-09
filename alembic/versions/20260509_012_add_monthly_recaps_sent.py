"""Add monthly_recaps_sent table — dedup pour le récap mensuel.

Revision ID: 012
Revises: 011
"""

import sqlalchemy as sa

from alembic import op

revision: str = "012"
down_revision: str | None = "011"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "monthly_recaps_sent",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("skipped", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "year", "month", name="uq_monthly_recap_tenant_month"),
    )
    op.create_index("ix_monthly_recaps_sent_tenant_id", "monthly_recaps_sent", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_monthly_recaps_sent_tenant_id", table_name="monthly_recaps_sent")
    op.drop_table("monthly_recaps_sent")
