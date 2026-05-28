"""Tests for qonto_invoices agent tools (full invoice lifecycle)."""

import uuid
from unittest.mock import AsyncMock, patch

import pytest

from src.agent.loop import _TOOL_DISPATCH, _WRITE_TOOLS, TOOLS
from src.websocket.protocol import WSResponse

# ---------------------------------------------------------------------------
# qonto_create_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_invoice_sends_post_with_draft_default():
    """POST /invoices is called and status defaults to 'draft'."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-1", "status": "draft"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        invoice_data = {
            "client_id": "client-abc",
            "issue_date": "2026-04-28",
            "due_date": "2026-05-28",
            "currency": "EUR",
            "payment_methods": [{"iban": "FR7630006000011234567890189"}],
            "items": [
                {
                    "title": "Consulting",
                    "quantity": 1,
                    "unit_price": {"value": "1000.00", "currency": "EUR"},
                    "vat_rate": "0.20",
                }
            ],
        }
        result = await qonto_create_invoice("tenant-1", invoice_data)

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "POST"
    assert command.endpoint == "/invoices"
    assert command.body["status"] == "draft"
    assert result == {"id": "inv-1", "status": "draft"}


@pytest.mark.asyncio
async def test_create_invoice_preserves_explicit_status():
    """An explicit status in invoice_data is not overwritten."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-2", "status": "finalized"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        invoice_data = {"client_id": "client-abc", "status": "finalized"}
        result = await qonto_create_invoice("tenant-1", invoice_data)

    command = mock_ws.send_command.call_args[0][1]
    assert command.body["status"] == "finalized"
    assert result == {"id": "inv-2", "status": "finalized"}


@pytest.mark.asyncio
async def test_create_invoice_error_propagation():
    """Error response from ws_manager is returned as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        result = await qonto_create_invoice("tenant-1", {"client_id": "client-abc"})

    assert result == {"error": "Proxy not connected"}


# ---------------------------------------------------------------------------
# qonto_update_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_invoice_sends_put():
    """PUT /invoices/{id} is called with the update body."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-1", "due_date": "2026-06-01"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_update_invoice

        result = await qonto_update_invoice("tenant-1", "inv-1", {"due_date": "2026-06-01"})

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "PUT"
    assert command.endpoint == "/invoices/inv-1"
    assert command.body == {"due_date": "2026-06-01"}
    assert result == {"id": "inv-1", "due_date": "2026-06-01"}


@pytest.mark.asyncio
async def test_update_invoice_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_update_invoice

        result = await qonto_update_invoice("tenant-1", "inv-1", {"due_date": "2026-06-01"})

    assert result == {"error": "Proxy not connected"}


# ---------------------------------------------------------------------------
# qonto_finalize_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finalize_invoice_sends_post():
    """POST /invoices/{id}/finalize is called with no body."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-1", "status": "finalized"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_finalize_invoice

        result = await qonto_finalize_invoice("tenant-1", "inv-1")

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "POST"
    assert command.endpoint == "/invoices/inv-1/finalize"
    assert result == {"id": "inv-1", "status": "finalized"}


@pytest.mark.asyncio
async def test_finalize_invoice_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_finalize_invoice

        result = await qonto_finalize_invoice("tenant-1", "inv-1")

    assert result == {"error": "Proxy not connected"}


# ---------------------------------------------------------------------------
# qonto_send_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_invoice_sends_post_with_body():
    """POST /invoices/{id}/send is called with send_data as body."""
    mock_response = WSResponse(id="any", status=200, data={"sent": True})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_send_invoice

        send_data = {"send_to": ["client@example.com"], "copy_to_self": True}
        result = await qonto_send_invoice("tenant-1", "inv-1", send_data)

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "POST"
    assert command.endpoint == "/invoices/inv-1/send"
    assert command.body == {"send_to": ["client@example.com"], "copy_to_self": True}
    assert result == {"sent": True}


@pytest.mark.asyncio
async def test_send_invoice_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_send_invoice

        result = await qonto_send_invoice("tenant-1", "inv-1", {"send_to": ["x@x.com"]})

    assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_send_invoice_works_without_email_title():
    """email_title is optional — the tool must forward send_data as-is, no validation."""
    mock_response = WSResponse(id="any", status=200, data={"sent": True})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_send_invoice

        send_data = {"send_to": ["client@example.com"], "copy_to_self": True}
        result = await qonto_send_invoice("tenant-1", "inv-1", send_data)

    command = mock_ws.send_command.call_args[0][1]
    assert "email_title" not in command.body
    assert command.body == {"send_to": ["client@example.com"], "copy_to_self": True}
    assert result == {"sent": True}


@pytest.mark.asyncio
async def test_send_invoice_forwards_email_title_when_provided():
    """When the agent generates an email_title, it must be forwarded untouched."""
    mock_response = WSResponse(id="any", status=200, data={"sent": True})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_send_invoice

        send_data = {
            "send_to": ["client@example.com"],
            "copy_to_self": True,
            "email_title": "Facture FAC-2026-012 – Lourimayar E.I.",
        }
        await qonto_send_invoice("tenant-1", "inv-1", send_data)

    command = mock_ws.send_command.call_args[0][1]
    assert command.body["email_title"] == "Facture FAC-2026-012 – Lourimayar E.I."


# ---------------------------------------------------------------------------
# qonto_get_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_invoice_sends_get():
    """GET /invoices/{id} is called for a single invoice lookup."""
    invoice_payload = {"id": "inv-1", "status": "finalized", "total_amount": {"value": "1200.00"}}
    mock_response = WSResponse(id="any", status=200, data=invoice_payload)

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_get_invoice

        result = await qonto_get_invoice("tenant-1", "inv-1")

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "GET"
    assert command.endpoint == "/invoices/inv-1"
    assert result == invoice_payload


@pytest.mark.asyncio
async def test_get_invoice_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_get_invoice

        result = await qonto_get_invoice("tenant-1", "inv-1")

    assert result == {"error": "Proxy not connected"}


# ---------------------------------------------------------------------------
# qonto_mark_invoice_paid
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mark_invoice_paid_sends_post():
    """POST /invoices/{id}/mark_paid is called with no body."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-1", "status": "paid"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_mark_invoice_paid

        result = await qonto_mark_invoice_paid("tenant-1", "inv-1")

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "POST"
    assert command.endpoint == "/invoices/inv-1/mark_paid"
    assert command.body is None
    assert result == {"id": "inv-1", "status": "paid"}


@pytest.mark.asyncio
async def test_mark_invoice_paid_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_mark_invoice_paid

        result = await qonto_mark_invoice_paid("tenant-1", "inv-1")

    assert result == {"error": "Proxy not connected"}


# ---------------------------------------------------------------------------
# qonto_cancel_invoice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cancel_invoice_sends_post():
    """POST /invoices/{id}/cancel is called with no body."""
    mock_response = WSResponse(id="any", status=200, data={"id": "inv-1", "status": "cancelled"})

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_cancel_invoice

        result = await qonto_cancel_invoice("tenant-1", "inv-1")

    tenant_called, command = mock_ws.send_command.call_args[0]
    assert tenant_called == "tenant-1"
    assert command.method == "POST"
    assert command.endpoint == "/invoices/inv-1/cancel"
    assert command.body is None
    assert result == {"id": "inv-1", "status": "cancelled"}


@pytest.mark.asyncio
async def test_cancel_invoice_error_propagation():
    """Error from ws_manager is surfaced as {'error': ...}."""
    mock_response = WSResponse(id="any", status=503, error="Proxy not connected")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_cancel_invoice

        result = await qonto_cancel_invoice("tenant-1", "inv-1")

    assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_cancel_invoice_api_error():
    """API-level error (e.g. invoice not finalized) is returned."""
    mock_response = WSResponse(id="any", status=422, error="Invoice must be finalized before cancellation")

    with patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_cancel_invoice

        result = await qonto_cancel_invoice("tenant-1", "inv-draft")

    assert result == {"error": "Invoice must be finalized before cancellation"}


# ---------------------------------------------------------------------------
# Tool registration in loop.py
# ---------------------------------------------------------------------------


def test_cancel_invoice_registered_in_tools():
    """qonto_cancel_invoice appears in the TOOLS list with correct schema."""
    tool_names = [t["name"] for t in TOOLS]
    assert "qonto_cancel_invoice" in tool_names
    tool = next(t for t in TOOLS if t["name"] == "qonto_cancel_invoice")
    assert "invoice_id" in tool["input_schema"]["properties"]
    assert "invoice_id" in tool["input_schema"]["required"]


def test_cancel_invoice_in_tool_dispatch():
    """qonto_cancel_invoice is wired in _TOOL_DISPATCH."""
    assert "qonto_cancel_invoice" in _TOOL_DISPATCH


def test_cancel_invoice_is_write_tool():
    """qonto_cancel_invoice is classified as a write operation."""
    assert "qonto_cancel_invoice" in _WRITE_TOOLS


# ---------------------------------------------------------------------------
# Item normalization (fix C) + issuer-IBAN auto-resolution (fix A)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_invoice_normalizes_item_quantity_and_unit_price():
    """quantity → string ; unit_price_value à plat → unit_price objet ; clé à plat retirée."""
    mock_response = WSResponse(id="any", status=200, data={"client_invoice": {"id": "inv-1"}})

    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices.resolve_items_to_library", new=AsyncMock()),
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        invoice_data = {
            "client_id": "c1",
            "payment_methods": [{"iban": "FR7630006000011234567890189"}],
            "items": [
                {"title": "Sony FX30", "quantity": 1, "unit_price_value": "1105.99", "vat_rate": 0.085},
            ],
        }
        await qonto_create_invoice("tenant-1", invoice_data)

    item = mock_ws.send_command.call_args[0][1].body["items"][0]
    assert item["quantity"] == "1"
    assert item["unit_price"] == {"value": "1105.99", "currency": "EUR"}
    assert "unit_price_value" not in item
    assert item["vat_rate"] == "0.085"


@pytest.mark.asyncio
async def test_create_invoice_injects_stored_iban():
    """Tier 1 : l'IBAN mémorisé dans le profil est injecté quand payment_methods manque."""
    mock_response = WSResponse(id="any", status=200, data={"client_invoice": {"id": "inv-2"}})
    stored = {"iban": "FR7630006000011234567890189"}

    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices._get_stored_payment_method", new=AsyncMock(return_value=stored)),
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        result = await qonto_create_invoice("tenant-1", {"client_id": "c1"}, db=object(), tenant_uuid=uuid.uuid4())

    body = mock_ws.send_command.call_args[0][1].body
    assert body["payment_methods"] == stored  # objet, pas tableau
    assert result == {"client_invoice": {"id": "inv-2"}}


@pytest.mark.asyncio
async def test_create_invoice_harvests_iban_from_existing_invoice():
    """Tier 2 : sans IBAN mémorisé, on le récupère d'une facture existante (GET /invoices) et on le cache."""
    harvested_pm = {"iban": "FR7630006000011234567890189", "beneficiary_name": "Moi EI"}

    def _send(_tenant, command):
        if command.method == "GET" and command.endpoint == "/invoices":
            return WSResponse(
                id="any",
                status=200,
                data={"client_invoices": [{"id": "old-1", "payment_methods": [harvested_pm]}]},
            )
        return WSResponse(id="any", status=200, data={"client_invoice": {"id": "inv-3"}})

    cache_mock = AsyncMock()
    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices._get_stored_payment_method", new=AsyncMock(return_value=None)),
        patch("src.agent.tools.qonto_invoices._cache_payment_method", new=cache_mock),
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(side_effect=_send)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        await qonto_create_invoice("tenant-1", {"client_id": "c1"}, db=object(), tenant_uuid=uuid.uuid4())

    post_command = mock_ws.send_command.call_args_list[-1][0][1]
    assert post_command.method == "POST"
    assert post_command.body["payment_methods"] == {"iban": "FR7630006000011234567890189"}  # objet iban-only
    cache_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_invoice_asks_for_iban_when_no_source():
    """Tier 3 : ni profil ni facture existante → needs_iban, et AUCUN POST."""
    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices._get_stored_payment_method", new=AsyncMock(return_value=None)),
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="any", status=200, data={"client_invoices": []}))

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        result = await qonto_create_invoice("tenant-1", {"client_id": "c1"}, db=object(), tenant_uuid=uuid.uuid4())

    assert result.get("needs_iban") is True
    assert "instruction" in result
    methods = [call.args[1].method for call in mock_ws.send_command.call_args_list]
    assert "POST" not in methods


@pytest.mark.asyncio
async def test_create_invoice_coerces_payment_methods_to_object():
    """payment_methods fourni en tableau → converti en OBJET (Qonto rejette le tableau)."""
    mock_response = WSResponse(id="any", status=200, data={"client_invoice": {"id": "inv-x"}})

    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        await qonto_create_invoice(
            "tenant-1",
            {
                "client_id": "c1",
                "payment_methods": [{"iban": "FR7630006000011234567890189", "beneficiary_name": "Moi", "type": "x"}],
            },
        )

    pm = mock_ws.send_command.call_args[0][1].body["payment_methods"]
    assert pm == {"iban": "FR7630006000011234567890189"}  # objet iban-only, beneficiary_name retiré


@pytest.mark.asyncio
async def test_create_invoice_fills_required_date_and_currency_defaults():
    """issue_date, due_date (J+30) et currency par défaut si absents (champs requis Qonto)."""
    from datetime import date, timedelta

    mock_response = WSResponse(id="any", status=200, data={"client_invoice": {"id": "inv-d"}})
    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=mock_response)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        await qonto_create_invoice(
            "tenant-1",
            {"client_id": "c1", "payment_methods": {"iban": "FR7630006000011234567890189"}},
        )

    body = mock_ws.send_command.call_args[0][1].body
    today = date.today()
    assert body["issue_date"] == today.isoformat()
    assert body["due_date"] == (today + timedelta(days=30)).isoformat()
    assert body["currency"] == "EUR"


@pytest.mark.asyncio
async def test_create_invoice_fixes_client_currency_locale_then_retries():
    """Si Qonto refuse faute de currency/locale sur le client, on PATCH le client et on réessaie."""
    posts = {"n": 0}

    def _send(_tenant, command):
        if command.method == "POST" and command.endpoint == "/invoices":
            posts["n"] += 1
            if posts["n"] == 1:
                return WSResponse(
                    id="x",
                    status=422,
                    error=(
                        "422: [{'code': 'required', 'detail': '`currency` must have a value.', "
                        "'source': {'pointer': '/data/attributes/customer/currency'}}, "
                        "{'code': 'required', 'detail': '`locale` must have a value.', "
                        "'source': {'pointer': '/data/attributes/customer/locale'}}]"
                    ),
                )
            return WSResponse(id="x", status=200, data={"client_invoice": {"id": "inv-ok"}})
        return WSResponse(id="x", status=200, data={"client": {"id": "c1"}})

    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(side_effect=_send)

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        result = await qonto_create_invoice(
            "tenant-1",
            {"client_id": "c1", "payment_methods": {"iban": "FR7630006000011234567890189"}},
        )

    sent = [call.args[1] for call in mock_ws.send_command.call_args_list]
    patches = [c for c in sent if c.method == "PATCH" and c.endpoint == "/clients/c1"]
    assert len(patches) == 1
    assert patches[0].body == {"currency": "EUR", "locale": "fr"}
    assert result == {"client_invoice": {"id": "inv-ok"}}


@pytest.mark.asyncio
async def test_create_invoice_does_not_retry_on_unrelated_error():
    """Une erreur sans rapport (proxy down) ne déclenche ni PATCH client ni retry."""
    with (
        patch("src.agent.tools.qonto_invoices.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_invoices.fire_and_forget_sync_invoice"),
    ):
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="x", status=503, error="Proxy not connected"))

        from src.agent.tools.qonto_invoices import qonto_create_invoice

        result = await qonto_create_invoice(
            "tenant-1",
            {"client_id": "c1", "payment_methods": {"iban": "FR7630006000011234567890189"}},
        )

    sent = [call.args[1] for call in mock_ws.send_command.call_args_list]
    assert all(c.method != "PATCH" for c in sent)
    assert result == {"error": "Proxy not connected"}
