"""Add header column to quote_snapshots.

Sert à afficher l'objet du devis (en-tête libre rempli sur Qonto) dans la
colonne « Objet » du tableau Factures du dashboard.

Revision ID: 016
Revises: 015
"""

import sqlalchemy as sa

from alembic import op

revision: str = "016"
down_revision: str | None = "015"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "quote_snapshots",
        sa.Column("header", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quote_snapshots", "header")
