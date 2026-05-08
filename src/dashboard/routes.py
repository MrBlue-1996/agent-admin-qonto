"""Routes FastAPI du dashboard — montées sous /dashboard/*.

En prod, Caddy expose `dashboard.bot.yannick.tech` qui réécrit vers /dashboard/* sur l'app.
En direct (`bot.yannick.tech/dashboard/`), les mêmes routes répondent — utile pour debug.
"""

import logging
from pathlib import Path

from fastapi import APIRouter, Cookie, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.auth import (
    COOKIE_NAME,
    SESSION_TTL,
    consume_magic_link,
    create_session,
    delete_session,
    verify_session,
)
from src.db import get_db
from src.models.tenant import Tenant

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

router = APIRouter(prefix="/dashboard")


@router.get("/", response_class=HTMLResponse)
async def dashboard_root(
    request: Request,
    token: str | None = None,
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Page d'accueil. Trois cas :
    - `?token=...` : on consomme le magic link, on pose le cookie, on redirige vers `/`.
    - cookie de session valide : on affiche le dashboard.
    - sinon : redirection vers /login.
    """
    if token:
        consumed = await consume_magic_link(db, token)
        if consumed is None:
            return RedirectResponse(url="login?error=invalid_token", status_code=302)
        tenant_id, user_id = consumed
        cookie_plaintext = await create_session(db, tenant_id, user_id)
        response = RedirectResponse(url=".", status_code=302)
        response.set_cookie(
            key=COOKIE_NAME,
            value=cookie_plaintext,
            max_age=int(SESSION_TTL.total_seconds()),
            httponly=True,
            secure=True,
            samesite="lax",
            path="/",
        )
        return response

    auth = await verify_session(db, session_cookie)
    if auth is None:
        return RedirectResponse(url="login", status_code=302)

    tenant_id, _user_id = auth
    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    tenant_name = tenant.name if tenant else "—"

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"tenant_name": tenant_name},
    )


@router.get("/login", response_class=HTMLResponse)
async def dashboard_login(request: Request, error: str | None = None) -> Response:
    """Page de login. Tranche 1a : juste un message expliquant comment se connecter.

    Le fallback email magique sera ajouté en tranche 6.
    """
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": error},
    )


@router.get("/logout")
async def dashboard_logout(
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Déconnexion. Supprime la session côté DB et le cookie côté client."""
    await delete_session(db, session_cookie)
    response = RedirectResponse(url="login", status_code=302)
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return response
