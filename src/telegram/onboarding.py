"""Onboarding message builders and reminder logic."""

import asyncio
import json
import logging
import uuid

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.tenant import Tenant, User
from src.models.tenant_profile import TenantProfile
from src.observability.llm_usage import record_anthropic
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

logger = logging.getLogger(__name__)

PROFILE_PROMPT = (
    "Tu veux me donner quelques infos sur ton activité ? "
    "Ça m'aidera à mieux t'assister. (Tu peux aussi dire 'plus tard')"
)

SKIP_KEYWORDS = {"plus tard", "non", "pas maintenant"}

EXTRACTION_SYSTEM = (
    "Extrais les informations business structurées du message utilisateur. "
    "Retourne un JSON avec les clés pertinentes parmi : "
    "activite, secteur, statut_juridique, nb_employes, localisation, services, notes. "
    "Ne retourne que du JSON valide, sans texte autour."
)


async def build_connect_qonto_message(
    session: AsyncSession,
    tenant_id: uuid.UUID,
) -> tuple[str, InlineKeyboardMarkup]:
    """Message « Se connecter avec Qonto » avec un bouton vers l'autorisation OAuth.

    Le bouton mène à `/oauth/qonto/start?tk=<code>` (lien à usage unique). Sert au
    post-paiement et à `/start` quand le compte est payé mais pas encore connecté.
    """
    from src.qonto.routes import create_connect_link

    code = await create_connect_link(session, tenant_id)
    url = f"{settings.webhook_base_url}/oauth/qonto/start?tk={code}"
    button = InlineKeyboardMarkup([[InlineKeyboardButton("Connecter mon compte Qonto", url=url)]])
    return "Dernière étape : connecte ton compte Qonto à Gary pour tout activer.", button


async def send_connect_qonto_message(
    bot,
    session: AsyncSession,
    tenant_id: uuid.UUID,
    chat_id: int,
) -> None:
    """Envoie le message « Se connecter avec Qonto » sur Telegram."""
    text, button = await build_connect_qonto_message(session, tenant_id)
    await bot.send_message(chat_id=chat_id, text=text, reply_markup=button)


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

    # Mention du dashboard dès l'activation : on présente l'outil maintenant
    # plutôt que d'attendre que le user le découvre tout seul.
    dashboard_url = settings.dashboard_base_url or "https://dashboard.bot.yannick.tech"
    await bot.send_message(
        chat_id=user.telegram_user_id,
        text=(
            "Astuce : tu peux aussi consulter ton dashboard analytique sur "
            f"{dashboard_url}\n"
            "Tape /dashboard pour recevoir un lien de connexion sécurisé "
            "(valable 5 minutes)."
        ),
    )

    if await should_prompt_profile(session, tenant_uuid):
        await bot.send_message(chat_id=user.telegram_user_id, text=PROFILE_PROMPT)


async def get_or_create_profile(session: AsyncSession, tenant_id: uuid.UUID) -> TenantProfile:
    result = await session.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_id))
    profile = result.scalar_one_or_none()
    if profile is None:
        profile = TenantProfile(tenant_id=tenant_id)
        session.add(profile)
        await session.flush()
    return profile


async def should_prompt_profile(session: AsyncSession, tenant_id: uuid.UUID) -> bool:
    profile = await get_or_create_profile(session, tenant_id)
    return not profile.profile_prompted


async def extract_profile(
    description: str,
    *,
    tenant_id: uuid.UUID | None = None,
) -> dict | None:
    """Extract structured profile data from a free-form description.

    Returns None if the model's reply is not valid JSON (e.g. when the user
    typed something that isn't a profile description like "ping"). Callers
    must treat None as "no profile captured" rather than crashing.
    """
    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    model = "claude-haiku-4-5-20251001"
    response = await client.messages.create(
        model=model,
        max_tokens=512,
        system=EXTRACTION_SYSTEM,
        messages=[{"role": "user", "content": description}],
    )
    asyncio.create_task(record_anthropic(response, tenant_id=tenant_id, model=model, context="onboarding_profile"))
    try:
        text = response.content[0].text if response.content else ""
        return json.loads(text)
    except (json.JSONDecodeError, IndexError, AttributeError):
        logger.warning("extract_profile: model returned non-JSON for input %r", description)
        return None


def is_skip_response(text: str) -> bool:
    return text.strip().lower() in SKIP_KEYWORDS


async def save_profile(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    profile_data: dict | None,
) -> None:
    profile = await get_or_create_profile(session, tenant_id)
    profile.profile_json = profile_data
    profile.profile_prompted = True
    await session.commit()
