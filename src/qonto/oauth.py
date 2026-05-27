"""Flux OAuth Qonto (HTTP pur) — autorisation, échange de code, refresh.

Aucun accès base de données ici : pur HTTP + parsing. Le service de cycle de
vie (src/qonto/tokens.py) orchestre persistance, chiffrement et concurrence.
Le refresh est rotatif : chaque appel renvoie un NOUVEAU refresh_token.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from src.qonto import config


class OAuthError(Exception):
    """Erreur renvoyée par le endpoint token (ex. invalid_grant).

    `error` porte le code OAuth standard, pour que tokens.py distingue un
    refresh mort (invalid_grant → abandon) d'une panne transitoire.
    """

    def __init__(self, error: str, description: str | None = None, status_code: int | None = None):
        self.error = error
        self.description = description
        self.status_code = status_code
        super().__init__(f"{error}: {description}" if description else error)


@dataclass
class TokenResponse:
    access_token: str
    refresh_token: str
    expires_in: int
    scope: str | None = None
    refresh_token_expires_in: int | None = None
    raw: dict[str, Any] | None = None


def build_authorize_url(state: str) -> str:
    params = {
        "client_id": config.oauth_client_id(),
        "redirect_uri": config.oauth_redirect_uri(),
        "response_type": "code",
        "scope": config.oauth_scopes(),
        "state": state,
    }
    return f"{config.oauth_authorize_url()}?{urlencode(params)}"


def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30.0)


def _headers() -> dict[str, str]:
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    staging = config.staging_token()
    if staging:
        headers["X-Qonto-Staging-Token"] = staging
    return headers


async def _post_token(form: dict[str, str]) -> TokenResponse:
    async with _new_client() as client:
        response = await client.post(config.oauth_token_url(), data=form, headers=_headers())

    if response.status_code >= 400:
        error = "oauth_error"
        description: str | None = None
        try:
            body = response.json()
            error = body.get("error", error)
            description = body.get("error_description")
        except Exception:
            description = response.text or None
        raise OAuthError(error, description, status_code=response.status_code)

    payload = response.json()
    refresh_exp = payload.get("refresh_token_expires_in")
    return TokenResponse(
        access_token=payload["access_token"],
        refresh_token=payload["refresh_token"],
        expires_in=int(payload["expires_in"]),
        scope=payload.get("scope"),
        refresh_token_expires_in=int(refresh_exp) if refresh_exp is not None else None,
        raw=payload,
    )


async def exchange_code(code: str) -> TokenResponse:
    return await _post_token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.oauth_redirect_uri(),
            "client_id": config.oauth_client_id(),
            "client_secret": config.oauth_client_secret(),
        }
    )


async def refresh(refresh_token: str) -> TokenResponse:
    return await _post_token(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": config.oauth_client_id(),
            "client_secret": config.oauth_client_secret(),
        }
    )
