import pytest
from cryptography.fernet import Fernet, InvalidToken

from src.config import settings
from src.security.encryption import decrypt, encrypt


def test_roundtrip_returns_original_plaintext(monkeypatch):
    monkeypatch.setattr(settings, "qonto_encryption_key", Fernet.generate_key().decode())
    secret = "qonto-refresh-token-abc123"
    assert decrypt(encrypt(secret)) == secret


def test_ciphertext_differs_from_plaintext(monkeypatch):
    monkeypatch.setattr(settings, "qonto_encryption_key", Fernet.generate_key().decode())
    secret = "sensitive"
    assert encrypt(secret) != secret


def test_decrypt_with_wrong_key_raises(monkeypatch):
    monkeypatch.setattr(settings, "qonto_encryption_key", Fernet.generate_key().decode())
    token = encrypt("secret")
    monkeypatch.setattr(settings, "qonto_encryption_key", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        decrypt(token)


def test_empty_key_in_production_raises(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "qonto_encryption_key", "")
    with pytest.raises(RuntimeError):
        encrypt("secret")
