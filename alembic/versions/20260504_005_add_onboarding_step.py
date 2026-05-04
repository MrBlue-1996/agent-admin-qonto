"""Add onboarding_step column to tenants.

Revision ID: 005
Revises: 004
"""

import sqlalchemy as sa

from alembic import op

revision: str = "005"
down_revision: str | None = "004"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "onboarding_step",
            sa.String(30),
            nullable=False,
            server_default="new",
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "onboarding_step")
