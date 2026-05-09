"""Envoi d'email transactionnel — Resend en prod, log-only en dev.

Aujourd'hui un seul cas d'usage : envoyer le magic link de login dashboard
pour le fallback « je n'ai pas accès au chat ». L'abstraction permet d'ajouter
d'autres usages plus tard sans multiplier les intégrations.

En l'absence de `resend_api_key` + `email_from_address` dans la config, on
retombe sur `LogOnlyEmailSender` qui ne fait que logger le contenu — utile
en dev, et utile en prod tant que le DNS du sender n'est pas finalisé.
"""

import logging
from typing import Protocol

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

_RESEND_ENDPOINT = "https://api.resend.com/emails"
_REQUEST_TIMEOUT_SECONDS = 10.0


class EmailSender(Protocol):
    async def send(self, *, to: str, subject: str, text: str) -> bool: ...


class LogOnlyEmailSender:
    """Loggue le contenu au lieu d'envoyer.

    Pratique en dev (pas besoin de configurer Resend) et en prod tant que le
    DNS du domaine sender n'est pas validé : le lien magique apparaît dans les
    logs du conteneur `app`, on peut le copier-coller à la main si besoin.
    """

    async def send(self, *, to: str, subject: str, text: str) -> bool:
        logger.info(
            "[email log-only] to=%s subject=%r text=\n%s",
            to,
            subject,
            text,
        )
        return True


class ResendEmailSender:
    """Envoie via l'API HTTP Resend (https://resend.com)."""

    def __init__(self, api_key: str, from_address: str) -> None:
        self.api_key = api_key
        self.from_address = from_address

    async def send(self, *, to: str, subject: str, text: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    _RESEND_ENDPOINT,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "from": self.from_address,
                        "to": [to],
                        "subject": subject,
                        "text": text,
                    },
                )
        except httpx.HTTPError:
            logger.exception("Resend send failed (network error) to=%s", to)
            return False

        if response.status_code >= 400:
            # On loggue les premiers 200 char de la réponse pour aider au debug
            # sans cracher des secrets potentiels dans les logs.
            logger.warning(
                "Resend send failed: %d to=%s body=%s",
                response.status_code,
                to,
                response.text[:200],
            )
            return False
        return True


def get_email_sender() -> EmailSender:
    """Renvoie le sender configuré (Resend si dispo, sinon log-only)."""
    if settings.resend_api_key and settings.email_from_address:
        return ResendEmailSender(settings.resend_api_key, settings.email_from_address)
    return LogOnlyEmailSender()
