import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import stripe
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.responses import RedirectResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from src.config import require_production_config, settings
from src.db import engine, get_db
from telegram import Update

logger = logging.getLogger(__name__)

bot_app = None
_health_check_task = None

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global bot_app, _health_check_task

    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    require_production_config()

    if settings.telegram_bot_token:
        from src.telegram.bot import create_bot_app, setup_webhook

        bot_app = create_bot_app()
        await bot_app.initialize()
        await setup_webhook(bot_app)

    from src.websocket.health import health_check_loop

    _health_check_task = asyncio.create_task(health_check_loop())

    yield

    if _health_check_task is not None:
        _health_check_task.cancel()
        try:
            await _health_check_task
        except asyncio.CancelledError:
            pass

    if bot_app is not None:
        await bot_app.shutdown()
    await engine.dispose()


app = FastAPI(title="Agent Qonto", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _bot_url() -> str:
    if settings.telegram_bot_username:
        return f"https://t.me/{settings.telegram_bot_username}"
    return "https://t.me/"


@app.get("/billing/success")
async def billing_success() -> RedirectResponse:
    return RedirectResponse(url=_bot_url(), status_code=302)


@app.get("/billing/cancel")
async def billing_cancel() -> RedirectResponse:
    return RedirectResponse(url=_bot_url(), status_code=302)


@app.post("/telegram/webhook")
@limiter.limit("120/minute")
async def telegram_webhook(request: Request) -> dict[str, str]:
    if bot_app is None:
        return {"status": "bot not configured"}
    data = await request.json()
    update = Update.de_json(data, bot_app.bot)
    await bot_app.process_update(update)
    return {"status": "ok"}


@app.post("/stripe/webhook")
@limiter.limit("60/minute")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(None, alias="stripe-signature"),
) -> dict[str, str]:
    from src.billing.webhooks import handle_stripe_webhook

    payload = await request.body()
    if not stripe_signature:
        raise HTTPException(status_code=400, detail="Missing Stripe signature")

    try:
        async for session in get_db():
            await handle_stripe_webhook(payload, stripe_signature, session)
    except stripe.error.SignatureVerificationError:
        raise HTTPException(status_code=400, detail="Invalid Stripe signature")
    except Exception:
        logger.exception("Stripe webhook processing failed")
        raise HTTPException(status_code=400, detail="Webhook processing failed") from None

    return {"status": "ok"}


@app.websocket("/ws/{tenant_id}")
async def websocket_proxy_endpoint(websocket: WebSocket, tenant_id: str) -> None:
    from src.websocket.server import websocket_endpoint

    await websocket_endpoint(websocket, tenant_id)
