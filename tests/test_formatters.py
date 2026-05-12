from src.agent.formatters import (
    format_invoice_list,
    format_pending_payments,
    format_quote_list,
    format_recap,
)

# ── format_pending_payments ──────────────────────────────────────────


def test_pending_renders_totals():
    data = {
        "unpaid_invoices_count": 3,
        "unpaid_invoices_total": 1500.00,
        "pending_quotes_count": 2,
        "pending_quotes_total": 800.50,
        "grand_total": 2300.50,
    }
    text = format_pending_payments(data)
    assert "1 500 €" in text
    assert "800,50 €" in text
    assert "2 300,50 €" in text
    assert "Factures impayées" in text
    assert "Devis en attente" in text


def test_pending_zero_grand_total():
    data = {
        "unpaid_invoices_count": 0,
        "unpaid_invoices_total": 0,
        "pending_quotes_count": 0,
        "pending_quotes_total": 0,
        "grand_total": 0,
    }
    text = format_pending_payments(data)
    assert "0 €" in text


def test_pending_handles_error():
    text = format_pending_payments({"error": "Proxy timeout"})
    assert "Proxy timeout" in text
    assert "Impossible" in text


# ── format_invoice_list ──────────────────────────────────────────────


def test_invoices_list_renders_each():
    data = {
        "client_invoices": [
            {
                "id": "inv-1",
                "number": "FA-001",
                "total_amount": {"value": "1200.00"},
                "due_date": "2026-05-31",
            },
            {
                "id": "inv-2",
                "number": "FA-002",
                "total_amount": {"value": "300.50"},
                "due_date": "2026-06-15",
            },
        ]
    }
    text = format_invoice_list(data)
    assert "FA-001" in text
    assert "FA-002" in text
    assert "1 200 €" in text
    assert "300,50 €" in text
    assert "(2)" in text


def test_invoices_list_empty():
    text = format_invoice_list({"client_invoices": []})
    assert "aucune" in text


def test_invoices_list_pagination_hint():
    data = {
        "client_invoices": [
            {"id": "inv-1", "number": "FA-001", "total_amount": {"value": "100"}, "due_date": "2026-01-01"}
        ],
        "meta": {"current_page": 1, "total_pages": 4},
    }
    text = format_invoice_list(data)
    assert "page 1 sur 4" in text


def test_invoices_list_error():
    text = format_invoice_list({"error": "Proxy disconnected"})
    assert "Impossible" in text
    assert "Proxy disconnected" in text


# ── format_quote_list ────────────────────────────────────────────────


def test_quotes_list_renders_each():
    data = {
        "quotes": [
            {
                "id": "q-1",
                "number": "D-001",
                "total_amount": {"value": "500.00"},
                "expiry_date": "2026-06-30",
            }
        ]
    }
    text = format_quote_list(data)
    assert "D-001" in text
    assert "500 €" in text
    assert "2026-06-30" in text


def test_quotes_list_empty():
    text = format_quote_list({"quotes": []})
    assert "aucun" in text


# ── format_recap ─────────────────────────────────────────────────────


def test_recap_combines_all():
    pending = {
        "unpaid_invoices_count": 1,
        "unpaid_invoices_total": 1000,
        "pending_quotes_count": 1,
        "pending_quotes_total": 500,
        "grand_total": 1500,
    }
    invoices = {
        "client_invoices": [
            {"id": "i-1", "number": "FA-1", "total_amount": {"value": "1000"}, "due_date": "2026-05-31"}
        ]
    }
    quotes = {
        "quotes": [
            {"id": "q-1", "number": "D-1", "total_amount": {"value": "500"}, "expiry_date": "2026-06-30"}
        ]
    }

    text = format_recap(pending, invoices, quotes)
    assert "1 500 €" in text
    assert "FA-1" in text
    assert "D-1" in text


def test_recap_truncates_long_lists():
    invoices = {
        "client_invoices": [
            {"id": f"i-{i}", "number": f"FA-{i:03}", "total_amount": {"value": "100"}, "due_date": "2026-01-01"}
            for i in range(8)
        ]
    }
    text = format_recap({}, invoices, {})
    assert "FA-000" in text
    assert "FA-004" in text
    assert "FA-005" not in text  # truncated at 5
    assert "et 3 de plus" in text
