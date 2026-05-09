"""Tests du module email sender (LogOnly + Resend + sélection auto)."""

from unittest.mock import patch

import httpx
import pytest

from src.email.sender import LogOnlyEmailSender, ResendEmailSender, get_email_sender


@pytest.mark.asyncio
async def test_log_only_sender_returns_true_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    sender = LogOnlyEmailSender()
    with caplog.at_level("INFO", logger="src.email.sender"):
        ok = await sender.send(to="user@example.com", subject="Test", text="Hello")
    assert ok is True
    assert any("user@example.com" in r.message and "Test" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_resend_sender_returns_true_on_201(httpx_mock_response: dict) -> None:
    sender = ResendEmailSender(api_key="test_key", from_address="noreply@example.com")

    async def mock_post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(201, json={"id": "msg_123"})

    with patch.object(httpx.AsyncClient, "post", new=mock_post):
        ok = await sender.send(to="user@example.com", subject="Hi", text="Body")
    assert ok is True


@pytest.mark.asyncio
async def test_resend_sender_returns_false_on_4xx() -> None:
    sender = ResendEmailSender(api_key="bad_key", from_address="noreply@example.com")

    async def mock_post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(401, text="Unauthorized")

    with patch.object(httpx.AsyncClient, "post", new=mock_post):
        ok = await sender.send(to="user@example.com", subject="Hi", text="Body")
    assert ok is False


@pytest.mark.asyncio
async def test_resend_sender_returns_false_on_network_error() -> None:
    sender = ResendEmailSender(api_key="x", from_address="y@z.com")

    async def mock_post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with patch.object(httpx.AsyncClient, "post", new=mock_post):
        ok = await sender.send(to="user@example.com", subject="Hi", text="Body")
    assert ok is False


def test_get_email_sender_falls_back_to_log_only_without_config() -> None:
    """Sans resend_api_key + email_from_address, on tombe sur LogOnly."""
    with patch("src.email.sender.settings") as mock_settings:
        mock_settings.resend_api_key = ""
        mock_settings.email_from_address = ""
        sender = get_email_sender()
    assert isinstance(sender, LogOnlyEmailSender)


def test_get_email_sender_picks_resend_when_configured() -> None:
    with patch("src.email.sender.settings") as mock_settings:
        mock_settings.resend_api_key = "re_secret_xxx"
        mock_settings.email_from_address = "noreply@bot.yannick.tech"
        sender = get_email_sender()
    assert isinstance(sender, ResendEmailSender)


def test_get_email_sender_falls_back_when_only_api_key_set() -> None:
    """Sans email_from_address, ne pas utiliser Resend (l'envoi échouerait)."""
    with patch("src.email.sender.settings") as mock_settings:
        mock_settings.resend_api_key = "re_secret_xxx"
        mock_settings.email_from_address = ""
        sender = get_email_sender()
    assert isinstance(sender, LogOnlyEmailSender)


@pytest.fixture
def httpx_mock_response() -> dict:
    """Fixture placeholder pour rendre la signature de test_resend_sender_returns_true_on_201
    plus claire ; on n'utilise pas la valeur dans le corps.
    """
    return {}
