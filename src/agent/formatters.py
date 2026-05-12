"""Pure-Python formatters that turn Qonto API dicts into Telegram-friendly text.

These bypass the LLM entirely for the most frequent read-only requests
(/solde, /factures, /devis, /recap), saving the full cost of an agent loop
(Sonnet/Haiku + tools + history + system).
"""

from typing import Any


def _euros(value: Any) -> str:
    """Render an amount value (string or number) as a French euro amount."""
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        return "—"
    if amount.is_integer():
        return f"{int(amount):,} €".replace(",", " ")
    return f"{amount:,.2f} €".replace(",", " ").replace(".", ",")


def _line_invoice(inv: dict) -> str:
    number = inv.get("number") or inv.get("id", "?")
    amount = _euros(inv.get("total_amount", {}).get("value"))
    due = inv.get("due_date") or "—"
    return f"• {number} — {amount} (échéance {due})"


def _line_quote(q: dict) -> str:
    number = q.get("number") or q.get("id", "?")
    amount = _euros(q.get("total_amount", {}).get("value"))
    expiry = q.get("expiry_date") or "—"
    return f"• {number} — {amount} (valide jusqu'au {expiry})"


def format_pending_payments(data: dict) -> str:
    """Render the result of qonto_pending_payments as plain text."""
    if "error" in data:
        return f"Impossible de récupérer le solde : {data['error']}"

    unpaid = data.get("unpaid_invoices_count", 0)
    unpaid_total = _euros(data.get("unpaid_invoices_total", 0))
    pending = data.get("pending_quotes_count", 0)
    pending_total = _euros(data.get("pending_quotes_total", 0))
    grand = _euros(data.get("grand_total", 0))

    lines = [
        f"💰 Total en attente : {grand}",
        "",
        f"• Factures impayées : {unpaid} ({unpaid_total})",
        f"• Devis en attente : {pending} ({pending_total})",
    ]
    return "\n".join(lines)


def format_invoice_list(data: dict, title: str = "Factures impayées") -> str:
    """Render a qonto_list_invoices payload as plain text."""
    if "error" in data:
        return f"Impossible de récupérer les factures : {data['error']}"

    invoices = data.get("client_invoices", [])
    if not invoices:
        return f"{title} : aucune."

    lines = [f"{title} ({len(invoices)}) :"]
    for inv in invoices:
        lines.append(_line_invoice(inv))

    meta = data.get("meta") or {}
    total_pages = meta.get("total_pages")
    if total_pages and total_pages > 1:
        lines.append(f"\n(page 1 sur {total_pages})")
    return "\n".join(lines)


def format_quote_list(data: dict, title: str = "Devis en attente") -> str:
    """Render a qonto_list_quotes payload as plain text."""
    if "error" in data:
        return f"Impossible de récupérer les devis : {data['error']}"

    quotes = data.get("quotes", [])
    if not quotes:
        return f"{title} : aucun."

    lines = [f"{title} ({len(quotes)}) :"]
    for q in quotes:
        lines.append(_line_quote(q))

    meta = data.get("meta") or {}
    total_pages = meta.get("total_pages")
    if total_pages and total_pages > 1:
        lines.append(f"\n(page 1 sur {total_pages})")
    return "\n".join(lines)


def format_recap(pending: dict, invoices: dict, quotes: dict) -> str:
    """Combined /recap view: totals + top items from invoices & quotes."""
    parts = [format_pending_payments(pending), ""]

    if "error" not in invoices:
        inv_list = invoices.get("client_invoices", [])
        if inv_list:
            parts.append("📄 Factures impayées :")
            for inv in inv_list[:5]:
                parts.append(_line_invoice(inv))
            if len(inv_list) > 5:
                parts.append(f"... et {len(inv_list) - 5} de plus")
            parts.append("")

    if "error" not in quotes:
        q_list = quotes.get("quotes", [])
        if q_list:
            parts.append("📝 Devis en attente :")
            for q in q_list[:5]:
                parts.append(_line_quote(q))
            if len(q_list) > 5:
                parts.append(f"... et {len(q_list) - 5} de plus")

    return "\n".join(parts).rstrip()
