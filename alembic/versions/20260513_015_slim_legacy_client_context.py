"""Slim legacy client_context.context_json down to projected fields only.

Revision ID: 015
Revises: 014

Pre-fix, _bootstrap_client_context stored full quotes/invoices objects in
context_json (items, address, footer, locale, payment_methods...). For an
80-quote client like MAISON KIRA, a single client_find injected ~240k tokens
into the LLM prompt — figé in DB and re-injected on every subsequent
client_find for that client.

This migration rewrites the JSONB blob in place to keep only the same
fields that _project_item now keeps. The data drop is intentional: when
the agent needs a quote's details, it calls qonto_quote_get(id) which
returns the full object on demand.
"""

import json

import sqlalchemy as sa

from alembic import op

revision: str = "015"
down_revision: str | None = "014"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


_QUOTE_FIELDS = ("id", "number", "status", "issue_date", "expiry_date", "client_id")
_INVOICE_FIELDS = (
    "id",
    "number",
    "status",
    "issue_date",
    "due_date",
    "finalized_at",
    "paid_at",
    "client_id",
)


def _slim_amount(amount):
    if not isinstance(amount, dict):
        return amount
    return {k: amount[k] for k in ("value", "currency") if k in amount}


def _slim_item(item, allowed):
    if not isinstance(item, dict):
        return item
    out = {k: item[k] for k in allowed if k in item}
    if "total_amount" in item:
        out["total_amount"] = _slim_amount(item["total_amount"])
    return out


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, context_json FROM client_context WHERE context_json IS NOT NULL")
    ).fetchall()

    for row_id, ctx in rows:
        if not isinstance(ctx, dict):
            continue
        new_ctx = dict(ctx)
        changed = False
        if isinstance(ctx.get("quotes"), list):
            new_ctx["quotes"] = [_slim_item(q, _QUOTE_FIELDS) for q in ctx["quotes"]]
            changed = True
        if isinstance(ctx.get("invoices"), list):
            new_ctx["invoices"] = [_slim_item(inv, _INVOICE_FIELDS) for inv in ctx["invoices"]]
            changed = True
        if changed and new_ctx != ctx:
            conn.execute(
                sa.text("UPDATE client_context SET context_json = CAST(:ctx AS JSONB) WHERE id = :id"),
                {"ctx": json.dumps(new_ctx), "id": row_id},
            )


def downgrade() -> None:
    # Irréversible — on ne reconstruit pas les items/address supprimés.
    pass
