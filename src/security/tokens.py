"""Token generation and hashing for proxy shared tokens.

We use SHA-256 (not bcrypt/argon2) because these are high-entropy random
tokens (256 bits from `secrets.token_urlsafe(32)`), not user-chosen passwords.
The plaintext is shown to the user once via Telegram and never stored.
"""

import hashlib
import secrets


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_token(plaintext: str, expected_hash: str) -> bool:
    return secrets.compare_digest(hash_token(plaintext), expected_hash)
