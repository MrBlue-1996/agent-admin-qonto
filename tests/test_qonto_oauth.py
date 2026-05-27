from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from src.config import settings
from src.qonto import oauth


def _mock_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)


def test_build_authorize_url_contains_oauth_params(monkeypatch):
    monkeypatch.setattr(settings, "qonto_oauth_authorize_url", "https://oauth.qonto.com/oauth2/auth")
    monkeypatch.setattr(settings, "qonto_oauth_client_id", "client-123")
    monkeypatch.setattr(settings, "qonto_oauth_redirect_uri", "https://bot.yannick.tech/oauth/qonto/callback")
    monkeypatch.setattr(settings, "qonto_oauth_scopes", "client.read offline_access")

    url = oauth.build_authorize_url("state-abc")
    parsed = urlparse(url)
    q = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "oauth.qonto.com"
    assert q["client_id"] == ["client-123"]
    assert q["redirect_uri"] == ["https://bot.yannick.tech/oauth/qonto/callback"]
    assert q["response_type"] == ["code"]
    assert q["scope"] == ["client.read offline_access"]
    assert q["state"] == ["state-abc"]


async def test_exchange_code_posts_authorization_code_grant(monkeypatch):
    captured = {}

    def handler(request):
        captured["body"] = request.content.decode()
        captured["ctype"] = request.headers.get("content-type", "")
        return httpx.Response(
            200,
            json={"access_token": "acc", "refresh_token": "ref", "expires_in": 3600, "scope": "client.read"},
        )

    monkeypatch.setattr(oauth, "_new_client", lambda: _mock_client(handler))
    monkeypatch.setattr(settings, "qonto_oauth_token_url", "https://oauth.qonto.com/oauth2/token")
    monkeypatch.setattr(settings, "qonto_oauth_client_id", "cid")
    monkeypatch.setattr(settings, "qonto_oauth_client_secret", "secret")
    monkeypatch.setattr(settings, "qonto_oauth_redirect_uri", "https://cb")
    monkeypatch.setattr(settings, "qonto_staging_token", "")

    tok = await oauth.exchange_code("the-code")
    body = parse_qs(captured["body"])

    assert "application/x-www-form-urlencoded" in captured["ctype"]
    assert body["grant_type"] == ["authorization_code"]
    assert body["code"] == ["the-code"]
    assert body["redirect_uri"] == ["https://cb"]
    assert body["client_id"] == ["cid"]
    assert body["client_secret"] == ["secret"]
    assert tok.access_token == "acc"
    assert tok.refresh_token == "ref"
    assert tok.expires_in == 3600


async def test_refresh_posts_refresh_grant_and_returns_rotated_tokens(monkeypatch):
    captured = {}

    def handler(request):
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"access_token": "new-acc", "refresh_token": "new-ref", "expires_in": 3600})

    monkeypatch.setattr(oauth, "_new_client", lambda: _mock_client(handler))
    monkeypatch.setattr(settings, "qonto_oauth_token_url", "https://oauth.qonto.com/oauth2/token")
    monkeypatch.setattr(settings, "qonto_oauth_client_id", "cid")
    monkeypatch.setattr(settings, "qonto_oauth_client_secret", "secret")
    monkeypatch.setattr(settings, "qonto_staging_token", "")

    tok = await oauth.refresh("old-ref")
    body = parse_qs(captured["body"])

    assert body["grant_type"] == ["refresh_token"]
    assert body["refresh_token"] == ["old-ref"]
    assert tok.access_token == "new-acc"
    assert tok.refresh_token == "new-ref"


async def test_refresh_raises_oauth_error_on_invalid_grant(monkeypatch):
    def handler(request):
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "expired"})

    monkeypatch.setattr(oauth, "_new_client", lambda: _mock_client(handler))
    monkeypatch.setattr(settings, "qonto_oauth_token_url", "https://oauth.qonto.com/oauth2/token")
    monkeypatch.setattr(settings, "qonto_staging_token", "")

    with pytest.raises(oauth.OAuthError) as exc:
        await oauth.refresh("dead-ref")
    assert exc.value.error == "invalid_grant"


async def test_staging_header_sent_when_configured(monkeypatch):
    captured = {}

    def handler(request):
        captured["staging"] = request.headers.get("x-qonto-staging-token")
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "expires_in": 3600})

    monkeypatch.setattr(oauth, "_new_client", lambda: _mock_client(handler))
    monkeypatch.setattr(settings, "qonto_oauth_token_url", "https://oauth-sandbox.staging.qonto.co/oauth2/token")
    monkeypatch.setattr(settings, "qonto_staging_token", "stg-1")

    await oauth.refresh("r")
    assert captured["staging"] == "stg-1"
