"""Add admin_sessions table — auth admin distincte des sessions clients.

Revision ID: 014
Revises: 013
"""

import sqlalchemy as sa

from alembic import op

revision: str = "014"
down_revision: str | None = "013"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "admin_sessions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("cookie_token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cookie_token_hash", name="uq_admin_sessions_cookie_hash"),
    )
    op.create_index(
        "ix_admin_sessions_cookie_token_hash",
        "admin_sessions",
        ["cookie_token_hash"],
    )


def downgrade() -> None:
    op.drop_index("ix_admin_sessions_cookie_token_hash", table_name="admin_sessions")
    op.drop_table("admin_sessions")
