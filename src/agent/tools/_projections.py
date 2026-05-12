"""Projections that strip Qonto list payloads down to the few fields the
agent actually needs to reason about a list of invoices, quotes or transactions.

The LLM never needs the full payload to decide what to do — items, locale,
payment_methods, address blocks etc. add thousands of tokens per call without
changing the agent's behaviour. When the user asks for a detail, the agent
calls the corresponding `_get_*` tool which returns the full object.
"""

from typing import Any

_INVOICE_LIST_FIELDS = (
    "id",
    "number",
    "status",
    "issue_date",
    "due_date",
    "finalized_at",
    "paid_at",
    "client_id",
)

_QUOTE_LIST_FIELDS = (
    "id",
    "number",
    "status",
    "issue_date",
    "expiry_date",
    "client_id",
)


def _slim_amount(amount: Any) -> Any:
    """Keep just the value+currency, drop sub-totals/tax breakdowns."""
    if not isinstance(amount, dict):
        return amount
    out: dict[str, Any] = {}
    if "value" in amount:
        out["value"] = amount["value"]
    if "currency" in amount:
        out["currency"] = amount["currency"]
    return out


def _slim_meta(meta: Any) -> dict[str, Any]:
    """Keep only pagination info so the model can decide whether to page."""
    if not isinstance(meta, dict):
        return {}
    out: dict[str, Any] = {}
    for key in ("current_page", "total_pages", "total_count", "per_page"):
        if key in meta:
            out[key] = meta[key]
    return out


def _project_item(item: dict, fields: tuple[str, ...]) -> dict[str, Any]:
    out = {k: item[k] for k in fields if k in item}
    if "total_amount" in item:
        out["total_amount"] = _slim_amount(item["total_amount"])
    return out


def project_invoice_list(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    invoices = payload.get("client_invoices")
    if not isinstance(invoices, list):
        return payload
    slim = [_project_item(inv, _INVOICE_LIST_FIELDS) for inv in invoices if isinstance(inv, dict)]
    result: dict[str, Any] = {"client_invoices": slim}
    if "meta" in payload:
        result["meta"] = _slim_meta(payload["meta"])
    return result


def project_quote_list(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    quotes = payload.get("quotes")
    if not isinstance(quotes, list):
        return payload
    slim = [_project_item(q, _QUOTE_LIST_FIELDS) for q in quotes if isinstance(q, dict)]
    result: dict[str, Any] = {"quotes": slim}
    if "meta" in payload:
        result["meta"] = _slim_meta(payload["meta"])
    return result
