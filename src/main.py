import asyncio
import logging
import secrets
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
_dashboard_resync_task = None
_monthly_recap_task = None
_tool_log_purge_task = None

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global bot_app, _health_check_task, _dashboard_resync_task, _monthly_recap_task, _tool_log_purge_task

    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    require_production_config()

    # Le dict en mémoire WSManager.connections est vide au boot. La table
    # proxy_connections.is_connected reflète l'ancienne session FastAPI et ment
    # tant qu'aucun appel ne tente d'utiliser le WS. Les proxies vivants vont
    # se reconnecter en quelques secondes (backoff capé à 5s côté Railway).
    from sqlalchemy import update as _sa_update

    from src.models.proxy import ProxyConnection as _ProxyConn

    async with engine.begin() as _conn:
        await _conn.execute(_sa_update(_ProxyConn).where(_ProxyConn.is_connected.is_(True)).values(is_connected=False))
    logger.info("Reset is_connected=false on all proxy_connections at boot")

    if settings.telegram_bot_token:
        from src.telegram.bot import create_bot_app, setup_webhook

        bot_app = create_bot_app()
        await bot_app.initialize()
        await setup_webhook(bot_app)

    from src.websocket.health import health_check_loop

    _health_check_task = asyncio.create_task(health_check_loop())

    from src.dashboard.cron import daily_full_resync_loop, monthly_recap_loop, purge_tool_call_logs_loop

    _dashboard_resync_task = asyncio.create_task(daily_full_resync_loop())
    _monthly_recap_task = asyncio.create_task(monthly_recap_loop())
    _tool_log_purge_task = asyncio.create_task(purge_tool_call_logs_loop())

    yield

    for task in (_health_check_task, _dashboard_resync_task, _monthly_recap_task, _tool_log_purge_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    if bot_app is not None:
        await bot_app.shutdown()
    await engine.dispose()


app = FastAPI(title="Agent Qonto", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

from src.dashboard.admin_routes import router as admin_router  # noqa: E402
from src.dashboard.routes import mount_static as _mount_dashboard_static  # noqa: E402
from src.dashboard.routes import router as dashboard_router  # noqa: E402
from src.qonto.routes import router as qonto_router  # noqa: E402
from src.web.signup import router as web_router  # noqa: E402

app.include_router(dashboard_router)
app.include_router(admin_router)
app.include_router(qonto_router)
app.include_router(web_router)
_mount_dashboard_static(app)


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
async def telegram_webhook(
    request: Request,
    secret_token: str | None = Header(None, alias="X-Telegram-Bot-Api-Secret-Token"),
) -> dict[str, str]:
    expected = settings.telegram_webhook_secret
    client_host = request.client.host if request.client else "?"
    if expected:
        if not secret_token or not secrets.compare_digest(secret_token, expected):
            logger.warning("telegram webhook: invalid secret_token from %s", client_host)
            raise HTTPException(status_code=401, detail="Invalid secret token")
    elif settings.environment == "production":
        # Garde-fou : en prod, pas de secret = on refuse tout. require_production_config
        # le vérifie déjà au démarrage, ce check est une seconde ligne de défense.
        logger.error("telegram webhook: secret not configured in production — rejecting %s", client_host)
        raise HTTPException(status_code=401, detail="Webhook secret not configured")
    else:
        logger.warning("telegram webhook: no secret configured (dev mode only)")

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


# Tolerant alias: some proxies end up with a trailing slash in CENTRAL_WS_URL
# (e.g. when the env var is hand-edited or normalized by the host). Without
# this alias, FastAPI's exact-match WebSocket router rejects /ws/{uuid}/ with
# 403 before our auth check ever runs, leading to a silent reconnect loop and
# the client never seeing the "Connecté !" notification.
@app.websocket("/ws/{tenant_id}/")
async def websocket_proxy_endpoint_trailing_slash(websocket: WebSocket, tenant_id: str) -> None:
    from src.websocket.server import websocket_endpoint

    await websocket_endpoint(websocket, tenant_id)
