"""Rename proxy_connections.shared_token to shared_token_hash.

We now store a SHA-256 hex digest instead of the plaintext token. The
plaintext is shown to the user once via Telegram and then discarded.

Revision ID: 006
Revises: 005
"""

from alembic import op

revision: str = "006"
down_revision: str | None = "005"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.alter_column(
        "proxy_connections",
        "shared_token",
        new_column_name="shared_token_hash",
    )


def downgrade() -> None:
    op.alter_column(
        "proxy_connections",
        "shared_token_hash",
        new_column_name="shared_token",
    )
