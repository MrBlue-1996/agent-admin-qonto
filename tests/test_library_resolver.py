"""Tests pour _library_resolver — résolution d'items vers la bibliothèque Qonto."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.websocket.protocol import WSResponse


@pytest.fixture
def fake_library() -> list[dict]:
    return [
        {"id": "p-cadreur", "title": "Cadreur"},
        {"id": "p-postprod", "title": "Post-production"},
        {"id": "p-frais-depl", "title": "Frais de déplacement"},
    ]


@pytest.mark.asyncio
async def test_resolver_attaches_existing_via_textual_match(fake_library):
    """Un titre identique normalisé doit pointer sur l'article existant sans appel LLM."""
    items = [{"title": "CADREUR", "quantity": 1, "unit_price": {"value": "800", "currency": "EUR"}, "vat_rate": "0.20"}]

    with (
        patch("src.agent.tools._library_resolver.list_all_products", AsyncMock(return_value=fake_library)),
        patch("src.agent.tools._library_resolver._semantic_match_batch", AsyncMock()) as mock_sem,
        patch("src.agent.tools._library_resolver.qonto_product_create", AsyncMock()) as mock_create,
    ):
        from src.agent.tools._library_resolver import resolve_items_to_library

        await resolve_items_to_library("tenant-1", items)

    assert items[0]["product_id"] == "p-cadreur"
    mock_sem.assert_not_called()
    mock_create.assert_not_called()


@pytest.mark.asyncio
async def test_resolver_uses_semantic_match_for_synonyms(fake_library):
    """Quand le textuel échoue, le batch sémantique décide use_existing."""
    items = [{"title": "Billet", "quantity": 1, "unit_price": {"value": "120", "currency": "EUR"}, "vat_rate": "0.20"}]

    with (
        patch("src.agent.tools._library_resolver.list_all_products", AsyncMock(return_value=fake_library)),
        patch(
            "src.agent.tools._library_resolver._semantic_match_batch",
            AsyncMock(return_value={"Billet": {"action": "use_existing", "product_id": "p-frais-depl"}}),
        ),
        patch("src.agent.tools._library_resolver.qonto_product_create", AsyncMock()) as mock_create,
    ):
        from src.agent.tools._library_resolver import resolve_items_to_library

        await resolve_items_to_library("tenant-1", items)

    assert items[0]["product_id"] == "p-frais-depl"
    mock_create.assert_not_called()


@pytest.mark.asyncio
async def test_resolver_creates_when_no_match(fake_library):
    """Quand le sémantique retourne create_new, on appelle qonto_product_create."""
    items = [
        {"title": "Maquillage", "quantity": 1, "unit_price": {"value": "250", "currency": "EUR"}, "vat_rate": "0.20"}
    ]

    with (
        patch("src.agent.tools._library_resolver.list_all_products", AsyncMock(return_value=fake_library)),
        patch(
            "src.agent.tools._library_resolver._semantic_match_batch",
            AsyncMock(return_value={"Maquillage": {"action": "create_new"}}),
        ),
        patch(
            "src.agent.tools._library_resolver.qonto_product_create",
            AsyncMock(return_value={"id": "p-makeup-new", "title": "Maquillage", "existed": False}),
        ) as mock_create,
    ):
        from src.agent.tools._library_resolver import resolve_items_to_library

        await resolve_items_to_library("tenant-1", items)

    assert items[0]["product_id"] == "p-makeup-new"
    mock_create.assert_awaited_once()
    kwargs = mock_create.await_args.kwargs
    assert kwargs["title"] == "Maquillage"
    assert kwargs["unit_price_value"] == "250"
    assert kwargs["vat_rate"] == "0.20"


@pytest.mark.asyncio
async def test_resolver_uses_dominant_vat_when_item_has_none():
    """Article auto-créé sans TVA → on applique le taux dominant de la biblio (plus '0')."""
    library = [
        {"id": "p1", "title": "Cadreur", "vat_rate": "0.20"},
        {"id": "p2", "title": "Montage", "vat_rate": "0.20"},
        {"id": "p3", "title": "Frais", "vat_rate": "0.085"},
    ]
    items = [{"title": "Maquillage", "quantity": 1, "unit_price": {"value": "250", "currency": "EUR"}}]  # sans vat_rate

    with (
        patch("src.agent.tools._library_resolver.list_all_products", AsyncMock(return_value=library)),
        patch(
            "src.agent.tools._library_resolver._semantic_match_batch",
            AsyncMock(return_value={"Maquillage": {"action": "create_new"}}),
        ),
        patch(
            "src.agent.tools._library_resolver.qonto_product_create",
            AsyncMock(return_value={"id": "p-new", "existed": False}),
        ) as mock_create,
    ):
        from src.agent.tools._library_resolver import resolve_items_to_library

        await resolve_items_to_library("tenant-1", items)

    assert mock_create.await_args.kwargs["vat_rate"] == "0.20"  # taux dominant, pas "0"


@pytest.mark.asyncio
async def test_resolver_skips_items_with_existing_product_id(fake_library):
    """Items avec product_id déjà rempli doivent être laissés intacts."""
    items = [
        {"title": "Cadreur", "product_id": "p-already-set"},
        {"title": "Inconnu", "unit_price": {"value": "100", "currency": "EUR"}, "vat_rate": "0.20"},
    ]

    with (
        patch("src.agent.tools._library_resolver.list_all_products", AsyncMock(return_value=fake_library)),
        patch(
            "src.agent.tools._library_resolver._semantic_match_batch",
            AsyncMock(return_value={"Inconnu": {"action": "create_new"}}),
        ),
        patch(
            "src.agent.tools._library_resolver.qonto_product_create",
            AsyncMock(return_value={"id": "p-inc", "existed": False}),
        ),
    ):
        from src.agent.tools._library_resolver import resolve_items_to_library

        await resolve_items_to_library("tenant-1", items)

    assert items[0]["product_id"] == "p-already-set"  # inchangé
    assert items[1]["product_id"] == "p-inc"  # créé


@pytest.mark.asyncio
async def test_semantic_batch_falls_back_to_create_when_haiku_fails():
    """Si Haiku plante (JSON invalide), on retourne create_new pour tous les titres."""
    library = [{"id": "p-1", "title": "Article 1"}]

    bad_response = MagicMock()
    block = MagicMock()
    block.text = "not a json at all"
    bad_response.content = [block]
    bad_response.usage = MagicMock()

    with patch("src.agent.tools._library_resolver.anthropic") as mock_anthropic:
        client = AsyncMock()
        client.messages.create = AsyncMock(return_value=bad_response)
        mock_anthropic.AsyncAnthropic.return_value = client

        from src.agent.tools._library_resolver import _semantic_match_batch

        result = await _semantic_match_batch(["Truc", "Bidule"], library, tenant_id="t-1")

    assert result == {"Truc": {"action": "create_new"}, "Bidule": {"action": "create_new"}}


@pytest.mark.asyncio
async def test_semantic_batch_rejects_hallucinated_product_id():
    """Si Haiku retourne un product_id absent de la biblio, fallback create_new."""
    library = [{"id": "p-real", "title": "Real Article"}]

    good_text = json.dumps({"Truc": {"action": "use_existing", "product_id": "p-fake-id"}})
    response = MagicMock()
    block = MagicMock()
    block.text = good_text
    response.content = [block]
    response.usage = MagicMock()

    with patch("src.agent.tools._library_resolver.anthropic") as mock_anthropic:
        client = AsyncMock()
        client.messages.create = AsyncMock(return_value=response)
        mock_anthropic.AsyncAnthropic.return_value = client

        from src.agent.tools._library_resolver import _semantic_match_batch

        result = await _semantic_match_batch(["Truc"], library, tenant_id="t-1")

    assert result == {"Truc": {"action": "create_new"}}


@pytest.mark.asyncio
async def test_resolver_is_noop_on_empty_items():
    from src.agent.tools._library_resolver import resolve_items_to_library

    result = await resolve_items_to_library("tenant-1", [])
    assert result == []


@pytest.mark.asyncio
async def test_list_all_products_paginates():
    """Si Qonto renvoie plusieurs pages, on les concatène."""
    page1 = WSResponse(
        id="t",
        status=200,
        data={"products": [{"id": "p1", "title": "A"}], "meta": {"total_pages": 2}},
    )
    page2 = WSResponse(
        id="t",
        status=200,
        data={"products": [{"id": "p2", "title": "B"}], "meta": {"total_pages": 2}},
    )

    with patch("src.agent.tools._library_resolver.ws_manager") as mock_ws:
        mock_ws.send_command = AsyncMock(side_effect=[page1, page2])

        from src.agent.tools._library_resolver import list_all_products

        result = await list_all_products("tenant-1")

    assert [p["id"] for p in result] == ["p1", "p2"]
    assert mock_ws.send_command.call_count == 2
