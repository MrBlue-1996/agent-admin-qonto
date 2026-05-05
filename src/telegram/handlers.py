import logging

import anthropic
from telegram.ext import ContextTypes

from src.agent.loop import run_agent
from src.agent.tools.transcribe import transcribe_voice
from src.billing.stripe_checkout import create_checkout_session
from src.config import settings
from src.db import async_session_factory
from src.models.conversation import ConversationMessage
from src.rag.entity_detector import extract_entities, should_index
from src.rag.indexer import index_text
from src.rag.metadata_extractor import extract_metadata_with_summary
from src.telegram.auth import get_or_create_tenant
from src.telegram.formatting import format_agent_text
from src.telegram.onboarding import (
    extract_profile,
    is_skip_response,
    save_profile,
    should_prompt_profile,
)
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update

logger = logging.getLogger(__name__)


async def _run_agent_safe(session, tenant_id, text: str) -> str:
    try:
        return await run_agent(session, tenant_id, text)
    except Exception:
        logger.exception("run_agent failed for tenant %s", tenant_id)
        return "Une erreur inattendue s'est produite. Réessayez dans quelques instants."


async def process_voice_memo(session, tenant_id, transcription: str) -> str | None:
    """Process transcription as a business memo. Returns confirmatory summary or None."""
    if not should_index(transcription):
        return None

    metadata = extract_entities(transcription)
    summary: str | None = None

    # LLM fallback when regex extraction is sparse
    if len(metadata) <= 1:
        llm_result = await extract_metadata_with_summary(transcription)
        summary = llm_result.pop("summary", None)
        metadata.update(llm_result)

    metadata["source_type"] = metadata.get("source_type", "voice_memo")

    await index_text(session, tenant_id, transcription, **metadata)

    if summary:
        return summary

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        system=(
            "Tu confirmes au freelance ce que tu as compris de son message vocal, de facon naturelle et concise. "
            "Commence par 'Ok' suivi de ce que tu vas faire ou retenir. "
            "Exemples : 'Ok, je cree les devis', 'Ok, j'ai bien note que ton entreprise fait des gateaux', "
            "'Ok, je modifie le devis pour passer a 1500 euros HT'. "
            "Si le message contient plus de 3 instructions distinctes, fais un resume plus detaille avec chaque point. "
            "Si une info critique est ambigue (ex: TTC ou HT?), ajoute une question."
        ),
        messages=[{"role": "user", "content": f"Message vocal transcrit : {transcription}"}],
    )
    return response.content[0].text


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_chat:
        return

    chat_id = update.effective_chat.id
    first_name = update.effective_user.first_name or "inconnu"

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            first_name,
        )

        step = tenant.onboarding_step

        if step in ("new", "payment_pending"):
            if step == "new":
                tenant.onboarding_step = "payment_pending"
                await session.commit()

            checkout_url = await create_checkout_session(update.effective_user.id)
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Je suis ton assistant Qonto.",
            )
            await context.bot.send_message(
                chat_id=chat_id,
                text="Pour commencer, active ton abonnement.",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Activer mon abonnement", url=checkout_url)]]
                ),
            )

        elif step == "paid":
            from sqlalchemy import select

            from src.models.proxy import ProxyConnection
            from src.security.tokens import generate_token, hash_token
            from src.telegram.onboarding import build_railway_messages

            # Re-running /start at "paid" rotates the proxy token.
            # The user only ever sees the plaintext through Telegram messages.
            proxy_result = await session.execute(select(ProxyConnection).where(ProxyConnection.tenant_id == tenant.id))
            proxy = proxy_result.scalar_one_or_none()
            if proxy is None:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="Erreur : configuration proxy introuvable. Contacte le support.",
                )
                return

            plaintext_token = generate_token()
            proxy.shared_token_hash = hash_token(plaintext_token)
            proxy.is_connected = False
            await session.commit()

            messages = await build_railway_messages(session, tenant.id, plaintext_token)
            for text, markup in messages:
                await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=markup)

        elif step == "active":
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Ton assistant Qonto est pret. Envoie-moi un message texte ou vocal.",
            )


GATE_MESSAGES = {
    "new": "Tu n'as pas encore d'abonnement. Tape /start pour commencer.",
    "payment_pending": "Ton paiement est en attente. Tape /start pour obtenir le lien de paiement.",
    "paid": "Ton proxy Qonto n'est pas encore connecte. Tape /start pour revoir les instructions.",
}


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat:
        return

    text = update.message.text or ""
    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            update.effective_user.first_name or "inconnu",
        )

        if tenant.onboarding_step != "active":
            msg = GATE_MESSAGES.get(tenant.onboarding_step, GATE_MESSAGES["new"])
            await context.bot.send_message(chat_id=chat_id, text=msg)
            return

        if await should_prompt_profile(session, tenant.id):
            if is_skip_response(text):
                await save_profile(session, tenant.id, None)
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="Pas de souci, on passe à la suite !",
                )
                return

            profile_data = await extract_profile(text)
            await save_profile(session, tenant.id, profile_data)
            if profile_data:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="Merci ! J'ai bien noté tes infos. Comment puis-je t'aider ?",
                )
                return
            # Profile extraction failed — the user typed something that isn't a
            # profile description (e.g. "ping"). Mark them as prompted (already
            # done by save_profile) and fall through to the agent so they get
            # a useful reply instead of silence.

        response = await _run_agent_safe(session, tenant.id, text)

    await context.bot.send_message(
        chat_id=chat_id, text=format_agent_text(response), parse_mode="HTML"
    )


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.effective_user or not update.effective_chat:
        return

    voice = update.message.voice or update.message.audio
    if not voice:
        return

    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        tenant, _user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            update.effective_user.first_name or "inconnu",
        )

        if tenant.onboarding_step != "active":
            msg = GATE_MESSAGES.get(tenant.onboarding_step, GATE_MESSAGES["new"])
            await context.bot.send_message(chat_id=chat_id, text=msg)
            return

        file = await context.bot.get_file(voice.file_id)
        audio_bytes = await file.download_as_bytearray()
        text = await transcribe_voice(bytes(audio_bytes))

        # Try memo pipeline first
        memo_summary = await process_voice_memo(session, tenant.id, text)
        if memo_summary:
            session.add(ConversationMessage(tenant_id=tenant.id, role="user", content=f"[Note vocale] {text}"))
            session.add(ConversationMessage(tenant_id=tenant.id, role="assistant", content=memo_summary))
            await session.commit()
            await context.bot.send_message(
                chat_id=chat_id, text=format_agent_text(memo_summary), parse_mode="HTML"
            )
            return

        # If not a memo, treat as regular command → agent loop
        response = await _run_agent_safe(session, tenant.id, f"[Note vocale] {text}")

    await context.bot.send_message(
        chat_id=chat_id, text=format_agent_text(response), parse_mode="HTML"
    )
