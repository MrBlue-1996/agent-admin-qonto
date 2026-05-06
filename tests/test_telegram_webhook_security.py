"""Tests for the secret_token guard on /telegram/webhook.

Without this guard, anyone with the URL can POST a forged Update and trigger
agent actions on behalf of any chat_id. The endpoint must verify Telegram's
X-Telegram-Bot-Api-Secret-Token header before processing.
"""

import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import settings


@pytest.fixture(autouse=True)
def _disable_rate_limiter():
    """slowapi keeps a process-wide cache of request counts that can leak
    between tests. Disable it during these tests to avoid 429s on rerun."""
    from src.main import limiter

    enabled = limiter.enabled
    limiter.enabled = False
    try:
        yield
    finally:
        limiter.enabled = enabled


@pytest.mark.asyncio
async def test_webhook_rejects_missing_secret_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "test-secret-xyz")

    response = await client.post("/telegram/webhook", json={"update_id": 1})

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid secret token"


@pytest.mark.asyncio
async def test_webhook_rejects_wrong_secret(client, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "test-secret-xyz")

    response = await client.post(
        "/telegram/webhook",
        json={"update_id": 1},
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-value"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_webhook_accepts_correct_secret_and_calls_process_update(client, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "good-secret-123")

    fake_bot = MagicMock()
    fake_bot_app = MagicMock()
    fake_bot_app.bot = fake_bot
    fake_bot_app.process_update = AsyncMock()
    monkeypatch.setattr("src.main.bot_app", fake_bot_app)

    fake_update = MagicMock()
    with patch("src.main.Update.de_json", return_value=fake_update) as mock_de_json:
        response = await client.post(
            "/telegram/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "good-secret-123"},
        )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    mock_de_json.assert_called_once()
    fake_bot_app.process_update.assert_awaited_once_with(fake_update)


@pytest.mark.asyncio
async def test_webhook_uses_constant_time_comparison(client, monkeypatch):
    """compare_digest prevents leaking the secret via timing side-channels.
    A naive == comparison would short-circuit on the first mismatching byte."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "good-secret-123")

    with patch("src.main.secrets.compare_digest", wraps=lambda a, b: a == b) as spy:
        await client.post(
            "/telegram/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )

    spy.assert_called_once_with("wrong", "good-secret-123")


@pytest.mark.asyncio
async def test_webhook_rejects_in_production_when_no_secret_configured(client, monkeypatch):
    """Defense-in-depth: even if require_production_config was bypassed,
    the endpoint itself refuses to run in prod without a secret."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")
    monkeypatch.setattr(settings, "environment", "production")

    response = await client.post("/telegram/webhook", json={"update_id": 1})

    assert response.status_code == 401
    assert response.json()["detail"] == "Webhook secret not configured"


@pytest.mark.asyncio
async def test_webhook_logs_invalid_secret_attempt(client, monkeypatch, caplog):
    monkeypatch.setattr(settings, "telegram_webhook_secret", "good-secret")

    with caplog.at_level(logging.WARNING, logger="src.main"):
        await client.post(
            "/telegram/webhook",
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )

    assert any("invalid secret_token" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_webhook_dev_mode_without_secret_logs_warning_and_allows(client, monkeypatch, caplog):
    """In development, no secret = the check is skipped, but we log a warning
    so it's loud if the env is misconfigured."""
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr("src.main.bot_app", None)

    with caplog.at_level(logging.WARNING, logger="src.main"):
        response = await client.post("/telegram/webhook", json={"update_id": 1})

    assert response.status_code == 200
    assert any("no secret configured" in r.message for r in caplog.records)
