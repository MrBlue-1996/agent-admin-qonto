"""Client API Qonto direct — porté du proxy Railway (proxy/src/qonto_client.py).

Même comportement que le client proxy (retry 429/5xx, réécriture d'endpoints)
mais authentifié par un token OAuth Bearer au lieu du couple slug:secret, et
ciblant la base configurée (prod ou bac à sable) avec le préfixe /v2. En bac à
sable, l'en-tête X-Qonto-Staging-Token est ajouté dès que le jeton est défini.
"""

import asyncio
from typing import Any

import httpx
from fastapi import HTTPException

from src.config import settings
from src.qonto.config import API_VERSION_PREFIX, api_base_url

_RETRY_STATUSES = {429, 500, 502, 503, 504}
_RETRY_WAIT_SECONDS = 2

_ENDPOINT_REWRITES: dict[str, str] = {
    "/invoices": "/client_invoices",
}


def _rewrite_endpoint(endpoint: str) -> str:
    for prefix, target in _ENDPOINT_REWRITES.items():
        if endpoint == prefix or endpoint.startswith(prefix + "/"):
            return target + endpoint[len(prefix) :]
    return endpoint


def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30.0)


async def api_fetch(
    access_token: str,
    method: str,
    endpoint: str,
    body: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Appel authentifié à l'API Qonto.

    Réessaie une fois sur 429/5xx après _RETRY_WAIT_SECONDS. Lève une
    HTTPException portant le statut et le détail Qonto en cas d'échec.
    """
    url = f"{api_base_url()}{API_VERSION_PREFIX}{_rewrite_endpoint(endpoint)}"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if settings.qonto_staging_token:
        headers["X-Qonto-Staging-Token"] = settings.qonto_staging_token

    params = {k: v for k, v in (query or {}).items() if v is not None}

    async with _new_client() as client:
        for attempt in range(2):  # 0 = première tentative, 1 = retry
            response = await client.request(
                method=method.upper(),
                url=url,
                headers=headers,
                params=params or None,
                json=body,
            )

            if response.status_code < 400:
                if response.content:
                    return response.json()
                return {}

            if attempt == 0 and response.status_code in _RETRY_STATUSES:
                await asyncio.sleep(_RETRY_WAIT_SECONDS)
                continue

            detail: Any = f"Qonto API error {response.status_code}"
            try:
                payload = response.json()
                if "errors" in payload:
                    detail = payload["errors"]
                elif "error" in payload:
                    detail = payload["error"]
                else:
                    detail = payload
            except Exception:
                detail = response.text or detail

            raise HTTPException(status_code=response.status_code, detail=detail)

    raise HTTPException(status_code=502, detail="Unexpected Qonto client error")
