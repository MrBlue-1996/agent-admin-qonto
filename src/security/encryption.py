"""Chiffrement symétrique (Fernet) des secrets au repos — tokens OAuth Qonto.

On utilise Fernet (AES-128-CBC + HMAC, authentifié) avec une clé unique par
déploiement (`QONTO_ENCRYPTION_KEY`, produite par `Fernet.generate_key()`).
La clé n'apparaît jamais dans les logs et n'est lue qu'au moment de chiffrer
ou déchiffrer, pour que monkeypatch/rotation fonctionne sans réimport.
"""

from cryptography.fernet import Fernet

from src.config import settings


def _fernet() -> Fernet:
    key = settings.qonto_encryption_key
    if not key:
        raise RuntimeError("QONTO_ENCRYPTION_KEY n'est pas configurée")
    return Fernet(key.encode("utf-8") if isinstance(key, str) else key)


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode("utf-8")).decode("utf-8")
