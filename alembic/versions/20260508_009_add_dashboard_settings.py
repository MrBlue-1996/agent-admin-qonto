"""Add dashboard_settings table (CA objective per tenant).

Revision ID: 009
Revises: 008
"""

import sqlalchemy as sa

from alembic import op

revision: str = "009"
down_revision: str | None = "008"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "dashboard_settings",
        sa.Column("tenant_id", sa.UUID(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("objective_mode", sa.String(length=10), nullable=False, server_default="annual"),
        sa.Column("objective_annual_cents", sa.BigInteger(), nullable=True),
        sa.Column("objective_monthly_cents", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )


def downgrade() -> None:
    op.drop_table("dashboard_settings")
