from telegram.ext import Application, CommandHandler, MessageHandler, filters

from src.config import settings
from src.telegram.handlers import (
    handle_dashboard,
    handle_devis,
    handle_factures,
    handle_message,
    handle_recap,
    handle_solde,
    handle_start,
    handle_voice,
)


def create_bot_app() -> Application:
    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler("start", handle_start))
    app.add_handler(CommandHandler("dashboard", handle_dashboard))
    app.add_handler(CommandHandler("solde", handle_solde))
    app.add_handler(CommandHandler("factures", handle_factures))
    app.add_handler(CommandHandler("devis", handle_devis))
    app.add_handler(CommandHandler("recap", handle_recap))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice))
    return app


async def setup_webhook(app: Application) -> None:
    webhook_url = f"{settings.webhook_base_url}/telegram/webhook"
    kwargs: dict = {"url": webhook_url}
    if settings.telegram_webhook_secret:
        kwargs["secret_token"] = settings.telegram_webhook_secret
    await app.bot.set_webhook(**kwargs)
