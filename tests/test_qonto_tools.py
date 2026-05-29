"""Tests for Qonto client and product agent tools."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.websocket.protocol import WSResponse


def _empty_public():
    """Default mock for search_company returning no results."""
    return AsyncMock(return_value={"results": []})


def _public_with_data(company_data=None):
    """Mock for search_company returning a company."""
    if company_data is None:
        company_data = {
            "nom": "ACME SAS",
            "siren": "123456789",
            "siret": "12345678900010",
            "adresse": "1 Rue de la Paix 75001 Paris",
            "tva_intracommunautaire": "FR32123456789",
            "dirigeants": [{"nom": "DUPONT", "prenoms": "JEAN", "qualite": "Président"}],
        }
    return AsyncMock(return_value={"results": [company_data]})


@pytest.mark.asyncio
async def test_client_find_sends_correct_command():
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _empty_public()),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"clients": [{"name": "ACME"}]})
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        await qonto_client_find("tenant-1", "ACME")

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "GET"
        assert command.endpoint == "/clients"
        assert command.query == {"search": "ACME"}


@pytest.mark.asyncio
async def test_client_create_sends_post():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=200, data={"id": "new-client-id"}))
        from src.agent.tools.qonto_clients import qonto_client_create

        result = await qonto_client_create("tenant-1", {"name": "New Corp", "kind": "company"})

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "POST"
        assert command.endpoint == "/clients"
        # currency/locale ajoutés par défaut (requis par Qonto pour facturer ce client)
        assert command.body == {"name": "New Corp", "kind": "company", "currency": "EUR", "locale": "fr"}
        assert result == {"id": "new-client-id"}


@pytest.mark.asyncio
async def test_client_find_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_client_create_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_create

        result = await qonto_client_create("tenant-1", {"name": "Fail Corp"})
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_client_find_bootstraps_projected_context_on_first_call():
    """Bootstrap stores only projected fields — no items/address/footer/locale."""
    tenant_uuid = uuid.uuid4()
    client_id = "cli_123"

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    full_quote = {
        "id": "q1",
        "number": "DEV-001",
        "status": "draft",
        "issue_date": "2026-05-01",
        "expiry_date": "2026-06-01",
        "client_id": client_id,
        "total_amount": {"value": "1000.00", "currency": "EUR", "sub_total": "833.33"},
        # Fields that must be stripped — they bloat the LLM prompt without value.
        "items": [{"title": "Long item desc " * 50}],
        "address": {"line_1": "1 rue", "line_2": "BP 99", "city": "Paris"},
        "footer": "Mentions légales très longues " * 20,
        "locale": "fr-FR",
        "payment_methods": ["bank_transfer", "card"],
    }
    full_invoice = {
        "id": "inv1",
        "number": "FAC-001",
        "status": "paid",
        "issue_date": "2026-04-01",
        "due_date": "2026-05-01",
        "finalized_at": "2026-04-01",
        "paid_at": "2026-04-15",
        "client_id": client_id,
        "total_amount": {"value": "500.00", "currency": "EUR"},
        "items": [{"title": "Big item"}],
        "address": {"line_1": "1 rue"},
        "footer": "Footer",
    }

    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _empty_public()),
    ):

        async def route_command(_tenant_id, cmd):
            if cmd.endpoint == "/clients":
                return WSResponse(
                    id=cmd.id,
                    status=200,
                    data={"clients": [{"id": client_id, "name": "ACME Corp"}]},
                )
            if cmd.endpoint == "/quotes":
                return WSResponse(id=cmd.id, status=200, data={"quotes": [full_quote]})
            if cmd.endpoint == "/invoices":
                return WSResponse(id=cmd.id, status=200, data={"client_invoices": [full_invoice]})
            return WSResponse(id=cmd.id, status=404, error="Not found")

        mock_ws.send_command = AsyncMock(side_effect=route_command)

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME", db=mock_db, tenant_uuid=tenant_uuid)

    assert result["clients"] == [{"id": client_id, "name": "ACME Corp"}]
    ctx_quote = result["client_context"]["quotes"][0]
    ctx_invoice = result["client_context"]["invoices"][0]
    # Projection kept the useful fields…
    assert ctx_quote["id"] == "q1"
    assert ctx_quote["number"] == "DEV-001"
    assert ctx_quote["status"] == "draft"
    assert ctx_quote["total_amount"] == {"value": "1000.00", "currency": "EUR"}  # slim_amount
    assert ctx_invoice["id"] == "inv1"
    assert ctx_invoice["paid_at"] == "2026-04-15"
    assert ctx_invoice["total_amount"] == {"value": "500.00", "currency": "EUR"}
    # …and dropped the bloat.
    for field in ("items", "address", "footer", "locale", "payment_methods"):
        assert field not in ctx_quote, f"quote should not contain {field}"
        assert field not in ctx_invoice, f"invoice should not contain {field}"


@pytest.mark.asyncio
async def test_client_find_truncates_public_registry_to_three():
    """When the public registry returns many matches, we cap at 3 to bound prompt size."""
    tenant_uuid = uuid.uuid4()
    many_companies = [
        {"nom": f"Match {i}", "siren": f"{100000000 + i}", "adresse": "x", "tva_intracommunautaire": ""}
        for i in range(10)
    ]

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = None
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", AsyncMock(return_value={"results": many_companies})),
    ):

        async def route_command(_tenant_id, cmd):
            if cmd.endpoint == "/clients":
                return WSResponse(id=cmd.id, status=200, data={"clients": []})
            return WSResponse(id=cmd.id, status=404, error="Not found")

        mock_ws.send_command = AsyncMock(side_effect=route_command)

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "Match", db=mock_db, tenant_uuid=tenant_uuid)

    assert "public_registry" in result
    assert len(result["public_registry"]) == 3


@pytest.mark.asyncio
async def test_client_find_returns_existing_context():
    tenant_uuid = uuid.uuid4()
    client_id = "cli_456"
    cached_context = {"quotes": [{"id": "q_old"}], "invoices": []}

    existing_record = MagicMock()
    existing_record.context_json = cached_context

    mock_db = AsyncMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = existing_record
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _empty_public()),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={"clients": [{"id": client_id, "name": "Old Corp"}]},
            )
        )

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "Old Corp", db=mock_db, tenant_uuid=tenant_uuid)

    assert result["client_context"] == cached_context


@pytest.mark.asyncio
async def test_client_find_no_bootstrap_without_db():
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _empty_public()),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={"clients": [{"id": "cli_789", "name": "NoDB Corp"}]},
            )
        )
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "NoDB Corp")

    assert "client_context" not in result


@pytest.mark.asyncio
async def test_client_find_no_clients_returns_result_without_context():
    mock_db = AsyncMock()
    tenant_uuid = uuid.uuid4()

    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _empty_public()),
    ):
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=200, data={"clients": []}))
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "Ghost", db=mock_db, tenant_uuid=tenant_uuid)

    assert result == {"clients": []}
    assert "client_context" not in result


@pytest.mark.asyncio
async def test_client_find_error_skips_bootstrap():
    mock_db = AsyncMock()
    tenant_uuid = uuid.uuid4()

    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME", db=mock_db, tenant_uuid=tenant_uuid)

    assert result == {"error": "Proxy not connected"}
    mock_db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_product_find_sends_correct_command():
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"products": [{"name": "Widget"}]})
        )
        from src.agent.tools.qonto_products import qonto_product_find

        result = await qonto_product_find("tenant-1", "Widget")

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "GET"
        assert command.endpoint == "/products"
        assert command.query == {"search": "Widget"}
        assert result == {"products": [{"name": "Widget"}]}


@pytest.mark.asyncio
async def test_product_find_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_products import qonto_product_find

        result = await qonto_product_find("tenant-1", "Widget")
        assert result == {"error": "Proxy not connected"}


@pytest.mark.asyncio
async def test_product_create_when_not_existing_sends_qonto_payload():
    """Find renvoie vide → on construit le bon payload Qonto et on POST."""
    responses = [
        WSResponse(id="t", status=200, data={"products": []}),  # find
        WSResponse(id="t", status=200, data={"product": {"id": "new-id", "title": "Étalonnage"}}),  # create
    ]
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(side_effect=responses)
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create(
            "tenant-1",
            title="Étalonnage",
            unit_price_value="650.00",
            vat_rate="0.085",
            product_type="service",
            unit="day",
        )

        # 2 appels : 1 find puis 1 create
        assert mock_ws.send_command.call_count == 2
        create_command = mock_ws.send_command.call_args_list[1][0][1]
        assert create_command.method == "POST"
        assert create_command.endpoint == "/products"
        assert create_command.body == {
            "title": "Étalonnage",
            "type": "service",
            "vat_rate": "0.085",
            "unit_price": {"value": "650.00", "currency": "EUR"},
            "unit": "day",
        }
        assert result == {"id": "new-id", "title": "Étalonnage", "existed": False}


@pytest.mark.asyncio
async def test_product_create_returns_existing_when_title_matches_normalized():
    """Find renvoie un article au titre équivalent (accents/casse) → on le retourne, pas de POST."""
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="t",
                status=200,
                data={"products": [{"id": "existing-42", "title": "ÉTALONNAGE"}]},
            )
        )
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create(
            "tenant-1",
            title="etalonnage",  # casse + accent différents
            unit_price_value="650",
            vat_rate="0.20",
            product_type="service",
        )

        # Un seul appel — le find — pas de POST de création
        assert mock_ws.send_command.call_count == 1
        assert result == {"id": "existing-42", "title": "ÉTALONNAGE", "existed": True}


@pytest.mark.asyncio
async def test_product_create_uses_provided_vat_without_harvesting():
    """TVA fournie → utilisée telle quelle, aucune moisson (juste find + create)."""
    responses = [
        WSResponse(id="t", status=200, data={"products": []}),  # find
        WSResponse(id="t", status=200, data={"product": {"id": "new-id", "title": "Montage"}}),  # create
    ]
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(side_effect=responses)
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create(
            "tenant-1",
            title="Montage",
            unit_price_value="500",
            vat_rate="0.20",
            product_type="service",
        )

        assert mock_ws.send_command.call_count == 2  # find + create, pas de moisson TVA
        create_body = mock_ws.send_command.call_args_list[1][0][1].body
        assert create_body["vat_rate"] == "0.20"
        assert result["existed"] is False


@pytest.mark.asyncio
async def test_product_create_without_vat_applies_dominant_rate():
    """TVA absente → on déduit le taux dominant des articles existants et on l'applique."""
    responses = [
        WSResponse(id="t", status=200, data={"products": []}),  # find (pas de doublon)
        WSResponse(  # moisson : la bibliothèque existante
            id="t",
            status=200,
            data={"products": [{"vat_rate": "0.20"}, {"vat_rate": "0.20"}, {"vat_rate": "0.085"}]},
        ),
        WSResponse(id="t", status=200, data={"product": {"id": "new-id", "title": "Cadrage"}}),  # create
    ]
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(side_effect=responses)
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create(
            "tenant-1",
            title="Cadrage",
            unit_price_value="700",
            product_type="service",
        )

        assert mock_ws.send_command.call_count == 3  # find + moisson + create
        create_body = mock_ws.send_command.call_args_list[2][0][1].body
        assert create_body["vat_rate"] == "0.20"  # taux dominant
        assert result["existed"] is False


@pytest.mark.asyncio
async def test_product_create_without_vat_and_empty_library_returns_needs_vat():
    """TVA absente + rien pour la déduire → needs_vat, et AUCUNE création."""
    responses = [
        WSResponse(id="t", status=200, data={"products": []}),  # find
        WSResponse(id="t", status=200, data={"products": []}),  # moisson : biblio vide
    ]
    with patch("src.agent.tools.qonto_products.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(side_effect=responses)
        from src.agent.tools.qonto_products import qonto_product_create

        result = await qonto_product_create(
            "tenant-1",
            title="Prestation inédite",
            unit_price_value="700",
            product_type="service",
        )

        assert result.get("needs_vat") is True
        assert "instruction" in result
        assert mock_ws.send_command.call_count == 2  # find + moisson, pas de POST de création


def test_most_common_vat_rate_picks_mode_and_ignores_blanks():
    from src.agent.tools.qonto_products import _most_common_vat_rate

    assert _most_common_vat_rate([]) is None
    assert _most_common_vat_rate([{"vat_rate": None}, {"vat_rate": ""}, {"vat_rate": "0.085"}]) == "0.085"
    assert _most_common_vat_rate([{"vat_rate": "0.20"}, {"vat_rate": "0.20"}, {"vat_rate": "0.085"}]) == "0.20"
    # Égalité de fréquence → on garde le taux le plus élevé (prudent).
    assert _most_common_vat_rate([{"vat_rate": "0.10"}, {"vat_rate": "0.20"}]) == "0.20"
    # Entrées non-dict ignorées.
    assert _most_common_vat_rate(["bogus", {"vat_rate": "0.055"}]) == "0.055"


@pytest.mark.asyncio
async def test_client_update_sends_patch():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(id="test", status=200, data={"id": "client-42", "name": "Updated Corp"})
        )
        from src.agent.tools.qonto_clients import qonto_client_update

        result = await qonto_client_update("tenant-1", "client-42", {"name": "Updated Corp"})

        command = mock_ws.send_command.call_args[0][1]
        assert command.method == "PATCH"
        assert command.endpoint == "/clients/client-42"
        assert command.body == {"name": "Updated Corp"}
        assert result == {"id": "client-42", "name": "Updated Corp"}


@pytest.mark.asyncio
async def test_client_update_returns_error_on_proxy_failure():
    with patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=503, error="Proxy not connected"))
        from src.agent.tools.qonto_clients import qonto_client_update

        result = await qonto_client_update("tenant-1", "client-42", {"name": "Fail"})
        assert result == {"error": "Proxy not connected"}


# --- Public registry fallback & auto-enrichment tests ---


@pytest.mark.asyncio
async def test_client_find_fallback_public_registry_when_no_qonto_client():
    """When no Qonto client found, return public registry results."""
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _public_with_data()),
    ):
        mock_ws.send_command = AsyncMock(return_value=WSResponse(id="test", status=200, data={"clients": []}))
        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")

    assert result["clients"] == []
    assert len(result["public_registry"]) == 1
    assert result["public_registry"][0]["siren"] == "123456789"
    assert result["public_registry"][0]["dirigeants"][0]["nom"] == "DUPONT"


@pytest.mark.asyncio
async def test_client_find_auto_enriches_missing_fields():
    """When Qonto client has missing address/vat, auto-fill from public data."""
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _public_with_data()),
    ):

        async def route_command(_tenant_id, cmd):
            if cmd.method == "GET":
                return WSResponse(
                    id=cmd.id,
                    status=200,
                    data={"clients": [{"id": "cli_1", "name": "ACME"}]},
                )
            if cmd.method == "PATCH":
                return WSResponse(id=cmd.id, status=200, data=cmd.body)
            return WSResponse(id=cmd.id, status=404, error="Not found")

        mock_ws.send_command = AsyncMock(side_effect=route_command)

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")

    assert result["auto_enriched"]["address"] == "1 Rue de la Paix 75001 Paris"
    assert result["auto_enriched"]["vat_number"] == "FR32123456789"
    assert result["public_registry"][0]["siren"] == "123456789"

    # Verify PATCH was called
    patch_call = [c for c in mock_ws.send_command.call_args_list if c[0][1].method == "PATCH"]
    assert len(patch_call) == 1
    assert patch_call[0][0][1].body["address"] == "1 Rue de la Paix 75001 Paris"


@pytest.mark.asyncio
async def test_client_find_no_update_when_fields_filled():
    """When Qonto client already has address and vat, don't update."""
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _public_with_data()),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={
                    "clients": [
                        {
                            "id": "cli_1",
                            "name": "ACME",
                            "address": "Existing Address",
                            "vat_number": "FR99999999999",
                        }
                    ]
                },
            )
        )

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")

    assert "auto_enriched" not in result
    assert result["public_registry"][0]["siren"] == "123456789"
    # Only one call (GET /clients), no PATCH
    assert mock_ws.send_command.await_count == 1


@pytest.mark.asyncio
async def test_client_find_saves_dirigeants_in_context():
    """When public data has directors, save them in client_context."""
    tenant_uuid = uuid.uuid4()
    client_id = "cli_dir"

    existing_record = MagicMock()
    existing_record.context_json = {"quotes": []}

    mock_db = AsyncMock()
    mock_execute_result = MagicMock()
    mock_execute_result.scalar_one_or_none.return_value = existing_record
    mock_db.execute = AsyncMock(return_value=mock_execute_result)

    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch("src.agent.tools.qonto_clients.search_company", _public_with_data()),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={
                    "clients": [
                        {
                            "id": client_id,
                            "name": "ACME",
                            "address": "Exists",
                            "vat_number": "Exists",
                        }
                    ]
                },
            )
        )

        from src.agent.tools.qonto_clients import qonto_client_find

        await qonto_client_find(
            "tenant-1",
            "ACME",
            db=mock_db,
            tenant_uuid=tenant_uuid,
        )

    assert existing_record.context_json["dirigeants"] == [{"nom": "DUPONT", "prenoms": "JEAN", "qualite": "Président"}]


@pytest.mark.asyncio
async def test_client_find_public_api_failure_doesnt_break():
    """If public API fails, qonto_client_find still works."""
    with (
        patch("src.agent.tools.qonto_clients.ws_manager") as mock_ws,
        patch(
            "src.agent.tools.qonto_clients.search_company",
            AsyncMock(side_effect=Exception("API down")),
        ),
    ):
        mock_ws.send_command = AsyncMock(
            return_value=WSResponse(
                id="test",
                status=200,
                data={"clients": [{"id": "cli_1", "name": "ACME"}]},
            )
        )

        from src.agent.tools.qonto_clients import qonto_client_find

        result = await qonto_client_find("tenant-1", "ACME")

    assert result["clients"] == [{"id": "cli_1", "name": "ACME"}]
    assert "public_registry" not in result
