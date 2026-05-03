"""Onboarding message builders and reminder logic."""

import asyncio
import logging
import uuid
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.proxy import ProxyConnection
from src.models.tenant import Tenant, User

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
        f"&SHARED_TOKEN={quote(proxy.shared_token, safe='')}"
        f"&CENTRAL_WS_URL={quote(f'{ws_url}/ws/{tenant_id}', safe='')}"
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



async def activate_tenant_on_proxy_connect(session: AsyncSession, tenant_id_str: str, bot) -> None:
    """Activate tenant and notify when proxy connects for the first time."""
    tenant_uuid = uuid.UUID(tenant_id_str)

    result = await session.execute(select(Tenant).where(Tenant.id == tenant_uuid))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.onboarding_step != "paid":
        return

    tenant.onboarding_step = "active"
    await session.commit()

    user_result = await session.execute(select(User).where(User.tenant_id == tenant_uuid))
    user = user_result.scalar_one_or_none()
    if user is None:
        return

    await bot.send_message(
        chat_id=user.telegram_user_id,
        text="Connecte ! Ton proxy Qonto est operationnel. Envoie-moi ton premier vocal.",
    )


async def schedule_setup_reminder(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    bot,
    delay_seconds: int = 3600,
) -> None:
    """Wait, then send a one-shot reminder if tenant is still in 'paid' state.

    In production, callers must provide a fresh session (not one that was open before the delay).
    The _schedule_onboarding_reminder helper in webhooks.py creates a fresh session.
    The delay_seconds=0 path (tests) works with any session.
    """
    if delay_seconds > 0:
        await asyncio.sleep(delay_seconds)

    result = await session.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None or tenant.onboarding_step != "paid":
        return

    user_result = await session.execute(select(User).where(User.tenant_id == tenant_id))
    user = user_result.scalar_one_or_none()
    if user is None:
        return

    await bot.send_message(
        chat_id=user.telegram_user_id,
        text="Tu n'as pas encore connecte ton proxy Qonto. "
        "Tape /start pour revoir les instructions de deploiement Railway.",
    )
