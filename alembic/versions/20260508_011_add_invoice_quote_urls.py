"""Add invoice_url to invoice_snapshots and quote_url to quote_snapshots.

Permet de cliquer sur le n° de facture / n° de devis dans le dashboard et
d'ouvrir directement la facture ou le devis chez Qonto. Ces URLs sont
renvoyées par l'API Qonto, on les capte juste à la synchro.

Revision ID: 011
Revises: 010
"""

import sqlalchemy as sa

from alembic import op

revision: str = "011"
down_revision: str | None = "010"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "invoice_snapshots",
        sa.Column("invoice_url", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "quote_snapshots",
        sa.Column("quote_url", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quote_snapshots", "quote_url")
    op.drop_column("invoice_snapshots", "invoice_url")
