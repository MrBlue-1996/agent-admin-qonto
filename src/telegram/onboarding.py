"""Onboarding message builders and reminder logic."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.proxy import ProxyConnection

logger = logging.getLogger(__name__)


async def build_railway_messages(session: AsyncSession, tenant_id: uuid.UUID) -> list[str]:
    """Build the Railway deploy instruction messages for a tenant."""
    result = await session.execute(
        select(ProxyConnection).where(ProxyConnection.tenant_id == tenant_id)
    )
    proxy = result.scalar_one_or_none()
    if proxy is None:
        return ["Erreur : configuration proxy introuvable. Contacte le support."]

    ws_url = settings.webhook_base_url.replace("https://", "wss://").replace("http://", "ws://")
    template_url = (
        f"{settings.railway_template_url}"
        f"?envs=SHARED_TOKEN,CENTRAL_WS_URL"
        f"&SHARED_TOKEN={proxy.shared_token}"
        f"&CENTRAL_WS_URL={ws_url}/ws/{tenant_id}"
    )

    return [
        f"Deploie ton proxy Qonto en un clic :\n{template_url}",
        "Dans Railway, ajoute tes identifiants Qonto :\n"
        "- QONTO_ORGANIZATION_SLUG : ton slug d'organisation\n"
        "- QONTO_SECRET_KEY : ta cle API secrete\n\n"
        "Une fois deploye, je detecterai automatiquement la connexion.",
    ]


async def send_onboarding_messages(bot, session: AsyncSession, tenant_id: uuid.UUID, chat_id: int) -> None:
    """Send the post-payment onboarding messages to the user."""
    await bot.send_message(chat_id=chat_id, text="Paiement recu ! Ton abonnement est actif.")

    messages = await build_railway_messages(session, tenant_id)
    for msg in messages:
        await bot.send_message(chat_id=chat_id, text=msg)
