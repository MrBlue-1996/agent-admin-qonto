"""Add tool_call_logs table — append-only, une ligne par appel d'outil.

Capture l'entrée et la sortie complètes de chaque appel d'outil de l'agent,
pour le debug/audit, l'analytics d'usage (outils morts) et la base d'evals.
Croissance bornée par une purge à 30 jours (voir src/dashboard/cron.py).

Revision ID: 017
Revises: 016
"""

import sqlalchemy as sa

from alembic import op

revision: str = "017"
down_revision: str | None = "016"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "tool_call_logs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "tenant_id",
            sa.UUID(),
            sa.ForeignKey("tenants.id"),
            nullable=False,
        ),
        sa.Column("tool_name", sa.String(80), nullable=False),
        sa.Column("tool_use_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("input_json", sa.JSON(), nullable=True),
        sa.Column("output_json", sa.JSON(), nullable=True),
        sa.Column("context", sa.String(80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tool_call_logs_created_at", "tool_call_logs", ["created_at"])
    op.create_index(
        "ix_tool_call_logs_tenant_created", "tool_call_logs", ["tenant_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_tool_call_logs_tenant_created", table_name="tool_call_logs")
    op.drop_index("ix_tool_call_logs_created_at", table_name="tool_call_logs")
    op.drop_table("tool_call_logs")
