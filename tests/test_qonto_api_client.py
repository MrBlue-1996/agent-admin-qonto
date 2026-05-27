import httpx
import pytest
from fastapi import HTTPException

from src.config import settings
from src.qonto import api_client


def _mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)


def _patch(monkeypatch, handler, *, base="https://thirdparty.qonto.com", staging=""):
    monkeypatch.setattr(api_client, "_new_client", lambda: _mock_client(handler))
    monkeypatch.setattr(settings, "qonto_api_base", base)
    monkeypatch.setattr(settings, "qonto_staging_token", staging)


async def test_sends_bearer_authorization_header(monkeypatch):
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"ok": True})

    _patch(monkeypatch, handler)
    result = await api_client.api_fetch("tok_abc123", "GET", "/quotes")
    assert seen["auth"] == "Bearer tok_abc123"
    assert result == {"ok": True}


async def test_joins_base_and_v2_prefix(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, json={})

    _patch(monkeypatch, handler, base="https://thirdparty.qonto.com/")
    await api_client.api_fetch("t", "GET", "/quotes")
    assert seen["url"] == "https://thirdparty.qonto.com/v2/quotes"


async def test_rewrites_invoices_to_client_invoices(monkeypatch):
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        return httpx.Response(200, json={})

    _patch(monkeypatch, handler)
    await api_client.api_fetch("t", "GET", "/invoices/42")
    assert seen["path"] == "/v2/client_invoices/42"


async def test_staging_header_present_in_sandbox(monkeypatch):
    seen = {}

    def handler(request):
        seen["staging"] = request.headers.get("x-qonto-staging-token")
        return httpx.Response(200, json={})

    _patch(
        monkeypatch,
        handler,
        base="https://thirdparty-sandbox.staging.qonto.co",
        staging="staging-xyz",
    )
    await api_client.api_fetch("t", "GET", "/quotes")
    assert seen["staging"] == "staging-xyz"


async def test_staging_header_absent_in_prod(monkeypatch):
    seen = {}

    def handler(request):
        seen["staging"] = request.headers.get("x-qonto-staging-token")
        return httpx.Response(200, json={})

    _patch(monkeypatch, handler)
    await api_client.api_fetch("t", "GET", "/quotes")
    assert seen["staging"] is None


async def test_retries_once_on_429_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"errors": ["rate limited"]})
        return httpx.Response(200, json={"ok": True})

    _patch(monkeypatch, handler)
    monkeypatch.setattr(api_client, "_RETRY_WAIT_SECONDS", 0)
    result = await api_client.api_fetch("t", "GET", "/quotes")
    assert calls["n"] == 2
    assert result == {"ok": True}


async def test_raises_http_exception_on_404(monkeypatch):
    def handler(request):
        return httpx.Response(404, json={"errors": [{"code": "not_found"}]})

    _patch(monkeypatch, handler)
    with pytest.raises(HTTPException) as exc:
        await api_client.api_fetch("t", "GET", "/quotes/999")
    assert exc.value.status_code == 404
