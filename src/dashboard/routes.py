"""Routes FastAPI du dashboard — montées sous /dashboard/*.

En prod, Caddy expose `dashboard.bot.yannick.tech` qui réécrit vers /dashboard/* sur l'app.
En direct (`bot.yannick.tech/dashboard/`), les mêmes routes répondent — utile pour debug.
"""

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.auth import (
    COOKIE_NAME,
    SESSION_TTL,
    consume_magic_link,
    create_session,
    delete_session,
    verify_session,
)
from src.dashboard.kpis import VALID_STATUSES, calc_ca_ytd_cents, cents_to_eur
from src.dashboard.sync import sync_full
from src.db import async_session_factory, get_db
from src.models.dashboard import (
    ClientSnapshot,
    DashboardSyncState,
    InvoiceSnapshot,
)
from src.models.tenant import Tenant

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

router = APIRouter(prefix="/dashboard")

_INVOICE_TABLE_LIMIT = 50


async def _run_sync_full(tenant_id_str: str, tenant_uuid: uuid.UUID) -> None:
    """Resync en background avec sa propre session DB (la session de la requête HTTP
    se ferme avant la fin du sync).
    """
    try:
        async with async_session_factory() as session:
            await sync_full(tenant_id_str, session, tenant_uuid)
    except Exception:
        logger.exception("dashboard background sync failed for tenant %s", tenant_uuid)


@router.get("/", response_class=HTMLResponse)
async def dashboard_root(
    request: Request,
    background_tasks: BackgroundTasks,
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

    sync_state = await db.get(DashboardSyncState, tenant_id)
    has_synced_once = sync_state is not None and sync_state.last_full_sync_at is not None

    invoice_count_stmt = select(InvoiceSnapshot).where(InvoiceSnapshot.tenant_id == tenant_id).limit(1)
    has_any_invoice = (await db.execute(invoice_count_stmt)).scalar_one_or_none() is not None

    if not has_synced_once and not has_any_invoice:
        # Première visite : on lance la synchro en arrière-plan, le user
        # rechargera dans quelques secondes.
        background_tasks.add_task(_run_sync_full, str(tenant_id), tenant_id)

    ca_ytd_cents = await calc_ca_ytd_cents(db, tenant_id)

    rows_stmt = (
        select(InvoiceSnapshot, ClientSnapshot.name)
        .outerjoin(
            ClientSnapshot,
            (ClientSnapshot.tenant_id == InvoiceSnapshot.tenant_id)
            & (ClientSnapshot.qonto_id == InvoiceSnapshot.client_qonto_id),
        )
        .where(
            InvoiceSnapshot.tenant_id == tenant_id,
            InvoiceSnapshot.status.in_(VALID_STATUSES),
        )
        .order_by(desc(InvoiceSnapshot.issue_date))
        .limit(_INVOICE_TABLE_LIMIT)
    )
    invoice_rows = (await db.execute(rows_stmt)).all()

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "tenant_name": tenant_name,
            "ca_ytd_label": cents_to_eur(ca_ytd_cents),
            "invoice_rows": invoice_rows,
            "is_initial_sync": not has_synced_once and not has_any_invoice,
            "last_synced_at": sync_state.last_full_sync_at if sync_state else None,
            "last_sync_error": sync_state.last_full_sync_error if sync_state else None,
        },
    )


@router.post("/refresh")
async def dashboard_refresh(
    background_tasks: BackgroundTasks,
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Bouton 'Rafraîchir' : déclenche un resync en arrière-plan."""
    auth = await verify_session(db, session_cookie)
    if auth is None:
        return RedirectResponse(url="login", status_code=302)
    tenant_id, _user_id = auth
    background_tasks.add_task(_run_sync_full, str(tenant_id), tenant_id)
    return RedirectResponse(url=".", status_code=303)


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
