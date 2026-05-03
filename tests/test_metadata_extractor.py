"""Tests for LLM metadata extractor — fused summary + extraction."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _make_response(text: str) -> MagicMock:
    block = MagicMock()
    block.text = text
    resp = MagicMock()
    resp.content = [block]
    return resp


def _mock_client(response: MagicMock) -> AsyncMock:
    client = AsyncMock()
    client.messages.create = AsyncMock(return_value=response)
    return client


FULL_JSON = json.dumps(
    {
        "summary": "Devis de 5000 EUR pour le client ACME, livraison le 15 juin.",
        "client_name": "ACME",
        "amount": 5000,
        "currency": "EUR",
        "reference_date": "2025-06-15",
    }
)

PARTIAL_JSON = json.dumps(
    {
        "summary": "Memo vocal sans montant ni client.",
        "client_name": None,
        "amount": None,
        "currency": None,
        "reference_date": None,
    }
)


@pytest.mark.asyncio
async def test_full_extraction():
    resp = _make_response(FULL_JSON)
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        mock_anthropic.AsyncAnthropic.return_value = _mock_client(resp)

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary("devis 5000 euros client ACME livraison 15 juin")

    assert result["summary"] == "Devis de 5000 EUR pour le client ACME, livraison le 15 juin."
    assert result["client_name"] == "ACME"
    assert result["amount"] == 5000
    assert result["currency"] == "EUR"
    assert result["reference_date"] == "2025-06-15"


@pytest.mark.asyncio
async def test_partial_extraction():
    resp = _make_response(PARTIAL_JSON)
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        mock_anthropic.AsyncAnthropic.return_value = _mock_client(resp)

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary("un memo vocal ordinaire sans info particuliere")

    assert result["summary"] == "Memo vocal sans montant ni client."
    assert result["client_name"] is None
    assert result["amount"] is None
    assert result["currency"] is None
    assert result["reference_date"] is None


@pytest.mark.asyncio
async def test_invalid_json_returns_fallback():
    resp = _make_response("this is not json at all")
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        mock_anthropic.AsyncAnthropic.return_value = _mock_client(resp)

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary("texte quelconque")

    assert result["summary"] == "texte quelconque"
    assert result["client_name"] is None
    assert result["amount"] is None


@pytest.mark.asyncio
async def test_api_error_returns_fallback():
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        client = AsyncMock()
        client.messages.create = AsyncMock(side_effect=RuntimeError("API down"))
        mock_anthropic.AsyncAnthropic.return_value = client

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary("test API failure")

    assert result["summary"] == "test API failure"
    assert result["client_name"] is None


@pytest.mark.asyncio
async def test_summary_always_present():
    """When the LLM returns valid JSON but summary is empty, fallback to truncated text."""
    data = json.dumps(
        {
            "summary": "",
            "client_name": "ACME",
            "amount": None,
            "currency": None,
            "reference_date": None,
        }
    )
    resp = _make_response(data)
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        mock_anthropic.AsyncAnthropic.return_value = _mock_client(resp)

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary("texte long pour tester le fallback du summary")

    assert result["summary"] == "texte long pour tester le fallback du summary"
    assert result["client_name"] == "ACME"


@pytest.mark.asyncio
async def test_fallback_truncates_long_text():
    long_text = "x" * 500
    with patch("src.rag.metadata_extractor.anthropic") as mock_anthropic:
        client = AsyncMock()
        client.messages.create = AsyncMock(side_effect=RuntimeError("boom"))
        mock_anthropic.AsyncAnthropic.return_value = client

        from src.rag.metadata_extractor import extract_metadata_with_summary

        result = await extract_metadata_with_summary(long_text)

    assert len(result["summary"]) == 200
