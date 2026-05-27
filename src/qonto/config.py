"""Accès typés à la configuration Qonto (URLs/scopes par environnement).

Point d'entrée unique pour le client API et le module OAuth : centralise la
base API, le préfixe de version, et les paramètres OAuth. Les valeurs viennent
de `settings` (donc de `.env`), prod par défaut, bac à sable par surcharge.
"""

from src.config import settings

# Préfixe de version de l'API Qonto. À garder EXACTEMENT — sans lui, 404 partout.
API_VERSION_PREFIX = "/v2"


def api_base_url() -> str:
    """Base de l'API sans slash final ; `api_fetch` ajoute le préfixe /v2."""
    return settings.qonto_api_base.rstrip("/")


def staging_token() -> str:
    return settings.qonto_staging_token


def oauth_authorize_url() -> str:
    return settings.qonto_oauth_authorize_url


def oauth_token_url() -> str:
    return settings.qonto_oauth_token_url


def oauth_client_id() -> str:
    return settings.qonto_oauth_client_id


def oauth_client_secret() -> str:
    return settings.qonto_oauth_client_secret


def oauth_redirect_uri() -> str:
    return settings.qonto_oauth_redirect_uri


def oauth_scopes() -> str:
    return settings.qonto_oauth_scopes
