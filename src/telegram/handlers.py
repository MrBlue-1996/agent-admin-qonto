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
from src.db import async_session_factory
from src.telegram.auth import get_tenant_for_telegram
from src.telegram.formatting import extract_buttons_and_strip, format_agent_text
from src.telegram.linking import link_telegram_from_code
from src.telegram.onboarding import (
    extract_profile,
    is_skip_response,
    save_profile,
    send_connect_qonto_message,
    should_prompt_profile,
)
from telegram import InlineKeyboardMarkup, Update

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


SIGNUP_PROMPT = "Pour utiliser Gary, inscris-toi d'abord sur le site pour créer ton compte."


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_chat:
        return

    chat_id = update.effective_chat.id
    first_name = update.effective_user.first_name or "inconnu"
    telegram_user_id = update.effective_user.id
    args = getattr(context, "args", None) or []
    code = args[0] if args else None

    async with async_session_factory() as session:
        if code:
            # Lien « Connecter Telegram » généré depuis le dashboard.
            tenant = await link_telegram_from_code(session, code, telegram_user_id)
            if tenant is None:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="Ce lien de connexion n'est plus valide. Génère-en un nouveau depuis ton tableau de bord.",
                )
                return
        else:
            resolved = await get_tenant_for_telegram(session, telegram_user_id)
            if resolved is None:
                await context.bot.send_message(chat_id=chat_id, text=f"Bienvenue {first_name} ! {SIGNUP_PROMPT}")
                return
            tenant, _user = resolved

        step = tenant.onboarding_step
        if step == "active":
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Ton assistant Qonto est pret. Envoie-moi un message texte ou vocal.",
            )
        elif step == "paid":
            await send_connect_qonto_message(context.bot, session, tenant.id, chat_id)
        else:  # new / payment_pending — compte créé sur le site, paiement pas finalisé
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"Bienvenue {first_name} ! Termine ton inscription sur le site pour activer Gary.",
            )


GATE_MESSAGES = {
    "new": "Ton inscription n'est pas finalisée. Termine-la sur le site.",
    "payment_pending": "Ton paiement n'est pas finalisé. Termine-le sur le site.",
    "paid": "Ton compte Qonto n'est pas encore connecté. Tape /start pour le relier.",
}


async def handle_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Génère un magic link vers le dashboard et l'envoie au user."""
    if not update.effective_user or not update.effective_chat:
        return

    chat_id = update.effective_chat.id

    async with async_session_factory() as session:
        resolved = await get_tenant_for_telegram(session, update.effective_user.id)
        if resolved is None:
            await context.bot.send_message(chat_id=chat_id, text=SIGNUP_PROMPT)
            return
        tenant, user = resolved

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
        resolved = await get_tenant_for_telegram(session, update.effective_user.id)
        if resolved is None:
            await context.bot.send_message(chat_id=chat_id, text=SIGNUP_PROMPT)
            return None
        tenant, _user = resolved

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
        resolved = await get_tenant_for_telegram(session, update.effective_user.id)
        if resolved is None:
            await context.bot.send_message(chat_id=chat_id, text=SIGNUP_PROMPT)
            return
        tenant, _user = resolved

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
        resolved = await get_tenant_for_telegram(session, update.effective_user.id)
        if resolved is None:
            await context.bot.send_message(chat_id=chat_id, text=SIGNUP_PROMPT)
            return
        tenant, _user = resolved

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
