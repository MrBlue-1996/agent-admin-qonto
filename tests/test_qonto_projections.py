from src.agent.tools._projections import project_invoice_list, project_quote_list


def test_invoice_list_keeps_only_essential_fields():
    payload = {
        "client_invoices": [
            {
                "id": "inv-1",
                "number": "FA-001",
                "status": "unpaid",
                "issue_date": "2026-05-01",
                "due_date": "2026-05-31",
                "client_id": "c-1",
                "total_amount": {"value": "1200.00", "currency": "EUR"},
                # Noise that should be stripped:
                "items": [{"title": "x", "quantity": 1, "unit_price": {"value": "1000"}}],
                "address": {"street": "...", "city": "..."},
                "payment_link": "https://...",
                "locale": "fr",
                "footer": "long boilerplate",
                "header": "more boilerplate",
            }
        ],
        "meta": {"current_page": 1, "total_pages": 3, "total_count": 60, "per_page": 25},
    }

    out = project_invoice_list(payload)

    assert len(out["client_invoices"]) == 1
    inv = out["client_invoices"][0]
    assert inv["id"] == "inv-1"
    assert inv["number"] == "FA-001"
    assert inv["status"] == "unpaid"
    assert inv["total_amount"] == {"value": "1200.00", "currency": "EUR"}
    assert "items" not in inv
    assert "address" not in inv
    assert "footer" not in inv

    assert out["meta"] == {"current_page": 1, "total_pages": 3, "total_count": 60, "per_page": 25}


def test_quote_list_strips_items_and_extras():
    payload = {
        "quotes": [
            {
                "id": "q-1",
                "number": "D-001",
                "status": "pending",
                "issue_date": "2026-05-01",
                "expiry_date": "2026-05-31",
                "client_id": "c-1",
                "total_amount": {"value": "500.00", "currency": "EUR"},
                "items": [{"title": "x"}],
                "header": "noise",
            }
        ]
    }

    out = project_quote_list(payload)

    q = out["quotes"][0]
    assert q["id"] == "q-1"
    assert "items" not in q
    assert "header" not in q


def test_invoice_list_handles_missing_fields_gracefully():
    payload = {"client_invoices": [{"id": "inv-1"}]}
    out = project_invoice_list(payload)
    assert out["client_invoices"] == [{"id": "inv-1"}]


def test_invoice_list_handles_non_dict_input():
    assert project_invoice_list("garbage") == "garbage"
    assert project_invoice_list({"unrelated": True}) == {"unrelated": True}


def test_quote_list_handles_non_dict_input():
    assert project_quote_list(None) is None
    assert project_quote_list({"unrelated": 1}) == {"unrelated": 1}


def test_pending_payments_works_with_projected_payload():
    """qonto_pending_payments sums invoices' total_amount.value — make sure
    the projected payload still has that nested structure."""
    payload = {
        "client_invoices": [
            {
                "id": "inv-1",
                "number": "FA-001",
                "status": "unpaid",
                "total_amount": {"value": "1200.00", "currency": "EUR"},
                "items": [{"title": "x"}],
            },
            {
                "id": "inv-2",
                "number": "FA-002",
                "status": "unpaid",
                "total_amount": {"value": "300.50", "currency": "EUR"},
                "items": [],
            },
        ]
    }
    projected = project_invoice_list(payload)
    total = sum(
        float(inv.get("total_amount", {}).get("value", "0"))
        for inv in projected.get("client_invoices", [])
    )
    assert total == 1500.50
