"""Tests for French company search tool."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.agent.tools.company_search import _compute_tva, search_company


def _fake_api_response() -> dict:
    return {
        "results": [
            {
                "nom_complet": "QONTO",
                "siren": "819543947",
                "siege": {
                    "siret": "81954394700013",
                    "adresse": "18 Rue de Navarin 75009 Paris",
                },
                "dirigeants": [
                    {"nom": "MUSIC", "prenoms": "ALEXANDRE", "qualite": "Président"},
                ],
            },
            {
                "nom_complet": "ACME SAS",
                "siren": "123456789",
                "siege": {
                    "siret": "12345678900010",
                    "adresse": "1 Rue de la Paix 75001 Paris",
                },
            },
        ],
    }


def _make_mock_response(json_data: dict, status_code: int = 200, error: Exception | None = None) -> MagicMock:
    """httpx.Response.json() is sync, so use MagicMock."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data
    if error:
        resp.raise_for_status.side_effect = error
    else:
        resp.raise_for_status.return_value = None
    return resp


def _make_mock_client(get_return=None, get_side_effect=None) -> AsyncMock:
    mock_client = AsyncMock()
    if get_side_effect:
        mock_client.get.side_effect = get_side_effect
    else:
        mock_client.get.return_value = get_return
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    return mock_client


class TestComputeTva:
    def test_known_siren(self):
        assert _compute_tva("819543947") == "FR13819543947"

    def test_zero_padded_key(self):
        result = _compute_tva("000000097")
        assert result.startswith("FR")
        assert len(result) == 13


class TestSearchCompany:
    @pytest.mark.asyncio
    async def test_successful_search(self):
        mock_client = _make_mock_client(get_return=_make_mock_response(_fake_api_response()))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            result = await search_company("Qonto")

        assert len(result["results"]) == 2
        first = result["results"][0]
        assert first["nom"] == "QONTO"
        assert first["siren"] == "819543947"
        assert first["siret"] == "81954394700013"
        assert first["adresse"] == "18 Rue de Navarin 75009 Paris"
        assert first["tva_intracommunautaire"] == "FR13819543947"
        assert first["dirigeants"] == [{"nom": "MUSIC", "prenoms": "ALEXANDRE", "qualite": "Président"}]

    @pytest.mark.asyncio
    async def test_dirigeants_empty_when_missing(self):
        mock_client = _make_mock_client(get_return=_make_mock_response(_fake_api_response()))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            result = await search_company("ACME")

        second = result["results"][1]
        assert second["dirigeants"] == []

    @pytest.mark.asyncio
    async def test_empty_results(self):
        mock_client = _make_mock_client(get_return=_make_mock_response({"results": []}))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            result = await search_company("entreprise inexistante xyz")

        assert result["results"] == []
        assert "Aucune" in result["message"]

    @pytest.mark.asyncio
    async def test_api_http_error(self):
        error = httpx.HTTPStatusError(
            "Service Unavailable",
            request=httpx.Request("GET", "https://example.com"),
            response=httpx.Response(503),
        )
        mock_client = _make_mock_client(get_return=_make_mock_response({}, status_code=503, error=error))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            result = await search_company("Qonto")

        assert "error" in result
        assert "503" in result["error"]

    @pytest.mark.asyncio
    async def test_api_connection_error(self):
        mock_client = _make_mock_client(get_side_effect=httpx.ConnectError("Connection refused"))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            result = await search_company("Qonto")

        assert "error" in result
        assert "Request failed" in result["error"]

    @pytest.mark.asyncio
    async def test_query_passed_as_param(self):
        mock_client = _make_mock_client(get_return=_make_mock_response({"results": []}))

        with patch("src.agent.tools.company_search.httpx.AsyncClient", return_value=mock_client):
            await search_company("Cafe de Flore")

        call_kwargs = mock_client.get.call_args
        assert call_kwargs[1]["params"]["q"] == "Cafe de Flore"
        assert call_kwargs[1]["params"]["per_page"] == 5
