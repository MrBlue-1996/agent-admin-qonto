"""Add metadata columns and tsvector to memory_embeddings

Revision ID: 002
Revises: 001
Create Date: 2026-05-03 00:00:00.000000+00:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: str | None = "001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "memory_embeddings"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("source_type", sa.String(50), nullable=True))
    op.add_column(TABLE, sa.Column("client_name", sa.String(255), nullable=True))
    op.add_column(TABLE, sa.Column("amount", sa.Numeric(12, 2), nullable=True))
    op.add_column(TABLE, sa.Column("currency", sa.String(3), nullable=True))
    op.add_column(TABLE, sa.Column("reference_date", sa.Date(), nullable=True))
    op.add_column(TABLE, sa.Column("external_id", sa.String(255), nullable=True))

    op.execute(
        f"""
        ALTER TABLE {TABLE}
        ADD COLUMN ts_content tsvector
        GENERATED ALWAYS AS (to_tsvector('french', coalesce(content, ''))) STORED
        """
    )

    op.create_index("ix_memory_embeddings_ts_content", TABLE, ["ts_content"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_memory_embeddings_ts_content", table_name=TABLE)
    op.drop_column(TABLE, "ts_content")
    op.drop_column(TABLE, "external_id")
    op.drop_column(TABLE, "reference_date")
    op.drop_column(TABLE, "currency")
    op.drop_column(TABLE, "amount")
    op.drop_column(TABLE, "client_name")
    op.drop_column(TABLE, "source_type")
