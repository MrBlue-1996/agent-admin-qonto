import asyncio
import logging

from telegram.ext import ContextTypes

from src.agent.formatters import (
    format_invoice_list,
    format_pending_payments,
    format_quote_list,
    format_recap,
)
from src.agent.loop import run_agent
from src.agent.tools.memory import save_memo
from src.agent.tools.qonto_reports import (
    qonto_list_invoices,
    qonto_list_quotes,
    qonto_pending_payments,
)
from src.agent.tools.transcribe import transcribe_voice
from src.billing.stripe_checkout import create_checkout_session
from src.db import async_session_factory
from src.telegram.auth import get_or_create_tenant
from src.telegram.formatting import extract_buttons_and_strip, format_agent_text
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


async def _index_voice_transcription_safe(tenant_id, transcription: str) -> None:
    """Persist a voice-note transcription into the tenant's RAG memory.

    Runs on its own DB session so a failure here doesn't break the message handling.
    """
    if not transcription:
        return
    try:
        async with async_session_factory() as memo_session:
            await save_memo(memo_session, tenant_id, f"[Note vocale] {transcription}")
    except Exception:
        logger.exception("save_memo failed for voice transcription, tenant %s", tenant_id)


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

            checkout_url = await create_checkout_session(update.effective_user.id, db=session)
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Je suis ton assistant Qonto.",
            )
            await context.bot.send_message(
                chat_id=chat_id,
                text="Pour commencer, active ton abonnement.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Activer mon abonnement", url=checkout_url)]]),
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


async def handle_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Génère un magic link vers le dashboard et l'envoie au user."""
    if not update.effective_user or not update.effective_chat:
        return

    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        tenant, user = await get_or_create_tenant(
            session,
            update.effective_user.id,
            update.effective_user.first_name or "inconnu",
        )

        if tenant.onboarding_step != "active":
            msg = GATE_MESSAGES.get(tenant.onboarding_step, GATE_MESSAGES["new"])
            await context.bot.send_message(chat_id=chat_id, text=msg)
            return

        from src.dashboard.auth import create_magic_link

        url = await create_magic_link(session, tenant.id, user.id)

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            "Voici ton lien personnel pour accéder à ton dashboard :\n"
            f"{url}\n\n"
            "Lien valable 5 minutes, à usage unique. Une fois connecté, tu y restes 30 jours."
        ),
        disable_web_page_preview=True,
    )


async def _ensure_active(update: Update, context: ContextTypes.DEFAULT_TYPE) -> str | None:
    """Return the active tenant_id (str) for the user, or None after sending a gate message."""
    if not update.effective_user or not update.effective_chat:
        return None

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
            return None

        return str(tenant.id)


async def handle_solde(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Slash command: /solde → totals of unpaid invoices and pending quotes.

    Bypasses the LLM — direct API call + Python formatting. Conversation
    history is not touched so the agent loop stays unaware of slash usage.
    """
    tenant_id = await _ensure_active(update, context)
    if tenant_id is None:
        return

    data = await qonto_pending_payments(tenant_id)
    text = format_pending_payments(data)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text)


async def handle_factures(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Slash command: /factures → list of unpaid invoices."""
    tenant_id = await _ensure_active(update, context)
    if tenant_id is None:
        return

    data = await qonto_list_invoices(tenant_id, status="unpaid")
    text = format_invoice_list(data)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text)


async def handle_devis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Slash command: /devis → list of pending quotes."""
    tenant_id = await _ensure_active(update, context)
    if tenant_id is None:
        return

    data = await qonto_list_quotes(tenant_id, status="pending")
    text = format_quote_list(data)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text)


async def handle_recap(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Slash command: /recap → solde + top unpaid invoices + top pending quotes."""
    tenant_id = await _ensure_active(update, context)
    if tenant_id is None:
        return

    pending = await qonto_pending_payments(tenant_id)
    invoices = await qonto_list_invoices(tenant_id, status="unpaid")
    quotes = await qonto_list_quotes(tenant_id, status="pending")
    text = format_recap(pending, invoices, quotes)
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text)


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

            profile_data = await extract_profile(text, tenant_id=tenant.id)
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

    clean_text, cta_buttons = extract_buttons_and_strip(response)
    markup = InlineKeyboardMarkup([[b] for b in cta_buttons]) if cta_buttons else None
    await context.bot.send_message(
        chat_id=chat_id,
        text=format_agent_text(clean_text),
        parse_mode="HTML",
        reply_markup=markup,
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
        transcription = await transcribe_voice(bytes(audio_bytes), tenant_id=tenant.id)

        # Index the transcription into RAG memory in the background so future
        # search_memo calls can retrieve it even after it falls outside the
        # conversation window.
        if transcription:
            asyncio.create_task(_index_voice_transcription_safe(tenant.id, transcription))

        agent_input = f"[Note vocale] {transcription}" if transcription else transcription
        response = await _run_agent_safe(session, tenant.id, agent_input)

    clean_text, cta_buttons = extract_buttons_and_strip(response)
    markup = InlineKeyboardMarkup([[b] for b in cta_buttons]) if cta_buttons else None
    await context.bot.send_message(
        chat_id=chat_id,
        text=format_agent_text(clean_text),
        parse_mode="HTML",
        reply_markup=markup,
    )
