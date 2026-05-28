"""Routes du dashboard liées au compte : connexion, déconnexion, réglages, liaison Telegram."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Cookie, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings as app_settings
from src.dashboard.auth import COOKIE_NAME, delete_session, verify_session
from src.dashboard.email_login import send_magic_link_via_email
from src.dashboard.routes_common import _eur_str_to_cents, templates
from src.db import get_db
from src.email.sender import get_email_sender
from src.models.dashboard import DashboardSettings
from src.telegram.linking import create_link_code

logger = logging.getLogger(__name__)

account_router = APIRouter()


@account_router.get("/connect-telegram")
async def dashboard_connect_telegram(
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """« Connecter Telegram » : génère un code de liaison et ouvre le bot.

    Redirige vers `t.me/<bot>?start=<code>`. Quand l'utilisateur lance le bot,
    `/start <code>` relie son chat Telegram à ce compte web.
    """
    auth = await verify_session(db, session_cookie)
    if auth is None:
        return RedirectResponse(url="login", status_code=302)
    tenant_id, user_id = auth
    code = await create_link_code(db, tenant_id, user_id)
    return RedirectResponse(url=f"https://t.me/{app_settings.telegram_bot_username}?start={code}", status_code=302)


@account_router.get("/reglages", response_class=HTMLResponse)
async def dashboard_reglages(
    request: Request,
    saved: int | None = None,
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Page de saisie de l'objectif annuel/mensuel."""
    auth = await verify_session(db, session_cookie)
    if auth is None:
        return RedirectResponse(url="login", status_code=302)
    tenant_id, _user_id = auth

    settings = await db.get(DashboardSettings, tenant_id)
    monthly_values = []
    if settings and settings.objective_monthly_cents:
        for m in range(1, 13):
            cents = settings.objective_monthly_cents.get(str(m))
            monthly_values.append("" if cents is None else f"{cents / 100:.0f}")
    else:
        monthly_values = [""] * 12

    annual_value = ""
    if settings and settings.objective_annual_cents is not None:
        annual_value = f"{settings.objective_annual_cents / 100:.0f}"

    return templates.TemplateResponse(
        request,
        "reglages.html",
        {
            "mode": settings.objective_mode if settings else "annual",
            "annual_value": annual_value,
            "monthly_values": monthly_values,
            "saved": bool(saved),
        },
    )


@account_router.post("/reglages")
async def dashboard_reglages_save(
    mode: str = Form(...),
    objective_annual: str | None = Form(default=None),
    m1: str | None = Form(default=None),
    m2: str | None = Form(default=None),
    m3: str | None = Form(default=None),
    m4: str | None = Form(default=None),
    m5: str | None = Form(default=None),
    m6: str | None = Form(default=None),
    m7: str | None = Form(default=None),
    m8: str | None = Form(default=None),
    m9: str | None = Form(default=None),
    m10: str | None = Form(default=None),
    m11: str | None = Form(default=None),
    m12: str | None = Form(default=None),
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Sauvegarde de l'objectif. Formulaire HTML classique."""
    auth = await verify_session(db, session_cookie)
    if auth is None:
        return RedirectResponse(url="login", status_code=302)
    tenant_id, _user_id = auth

    if mode not in ("annual", "monthly"):
        mode = "annual"

    settings = await db.get(DashboardSettings, tenant_id)
    if settings is None:
        settings = DashboardSettings(tenant_id=tenant_id)
        db.add(settings)

    settings.objective_mode = mode
    if mode == "annual":
        settings.objective_annual_cents = _eur_str_to_cents(objective_annual)
        settings.objective_monthly_cents = None
    else:
        monthly_inputs = [m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12]
        monthly_cents: dict[str, int] = {}
        for idx, raw in enumerate(monthly_inputs, start=1):
            cents = _eur_str_to_cents(raw)
            if cents is not None:
                monthly_cents[str(idx)] = cents
        settings.objective_monthly_cents = monthly_cents or None
        settings.objective_annual_cents = None
    settings.updated_at = datetime.now(UTC)

    await db.commit()
    return RedirectResponse(url="reglages?saved=1", status_code=303)


@account_router.get("/login", response_class=HTMLResponse)
async def dashboard_login(
    request: Request,
    error: str | None = None,
    sent: int | None = None,
) -> Response:
    """Page de login. Affiche le canal Telegram principal + le fallback email.

    `?sent=1` après un POST /login/email réussi → on affiche le message
    « si l'email correspond à un compte, un lien vient d'être envoyé ».
    """
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": error, "sent": bool(sent)},
    )


@account_router.post("/login/email")
async def dashboard_login_email(
    email: str = Form(...),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Envoie un magic link à l'email saisi (s'il correspond à un compte Stripe).

    Anti-énumération : on redirige toujours vers `/login?sent=1`, qu'on ait
    trouvé un compte ou pas. Pas de leak « cet email existe ».
    """
    sender = get_email_sender()
    sent_count = await send_magic_link_via_email(db, email, sender)
    logger.info("dashboard_login_email: sent=%d for email=%s", sent_count, email)
    # `../login?sent=1` remonte d'un niveau depuis /dashboard/login/email vers
    # /dashboard/login. Un path absolu comme /dashboard/login casse derrière le
    # reverse-proxy Caddy qui réécrit /<x> vers /dashboard/<x> sur l'app.
    return RedirectResponse(url="../login?sent=1", status_code=303)


@account_router.get("/logout")
async def dashboard_logout(
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Déconnexion. Supprime la session côté DB et le cookie côté client."""
    await delete_session(db, session_cookie)
    response = RedirectResponse(url="login", status_code=302)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return response
