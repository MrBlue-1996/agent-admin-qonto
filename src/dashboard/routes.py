"""Routes FastAPI du dashboard — montées sous /dashboard/*.

En prod, Caddy expose `dashboard.bot.yannick.tech` qui réécrit vers /dashboard/* sur l'app.
En direct (`bot.yannick.tech/dashboard/`), les mêmes routes répondent — utile pour debug.

Ce module porte le tableau de bord (accueil, rafraîchir, fragment factures HTMX) et
agrège les routes « compte » (login/réglages/…) définies dans routes_account.
"""

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.auth import COOKIE_NAME, SESSION_TTL, consume_magic_link, create_session, verify_session
from src.dashboard.invoices import list_clients_for_filter, list_invoices
from src.dashboard.kpis import (
    annual_objective_cents,
    calc_ca_ytd_cents,
    calc_conversion_rate,
    calc_monthly_ca_cents,
    calc_panier_moyen_ht_cents,
    calc_per_client_stats,
    cents_to_eur,
    monthly_objective_cents,
)
from src.dashboard.routes_account import account_router
from src.dashboard.routes_common import (
    _INVOICE_TABLE_LIMIT,
    STATIC_DIR,
    _build_factures_next_url,
    _normalize_status_filter,
    _run_sync_full,
    templates,
)
from src.db import get_db
from src.models.dashboard import DashboardSettings, DashboardSyncState, InvoiceSnapshot
from src.models.tenant import Tenant

router = APIRouter(prefix="/dashboard")


def mount_static(app) -> None:
    """Monte le CSS compilé sous /dashboard/static — appelé depuis main.py.

    `APIRouter.mount` ne fonctionne pas comme un préfixe : il faut monter
    sur l'app principale en utilisant le chemin complet.
    """
    app.mount(
        "/dashboard/static",
        StaticFiles(directory=str(STATIC_DIR)),
        name="dashboard-static",
    )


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

    today = date.today()
    ca_ytd_cents = await calc_ca_ytd_cents(db, tenant_id, today=today)
    panier_moyen_cents = await calc_panier_moyen_ht_cents(db, tenant_id, today=today)
    conversion_rate = await calc_conversion_rate(db, tenant_id, today=today)
    client_stats = await calc_per_client_stats(db, tenant_id, today=today)

    monthly_n = await calc_monthly_ca_cents(db, tenant_id, today.year)
    monthly_n_minus_1 = await calc_monthly_ca_cents(db, tenant_id, today.year - 1)

    settings = await db.get(DashboardSettings, tenant_id)
    monthly_obj = monthly_objective_cents(settings)
    annual_obj = annual_objective_cents(settings)

    objective_label = cents_to_eur(annual_obj) if annual_obj is not None else None
    if annual_obj is not None and annual_obj > 0:
        objective_progress_pct = round(100 * ca_ytd_cents / annual_obj)
    else:
        objective_progress_pct = None

    invoice_rows = await list_invoices(
        db,
        tenant_id,
        status="all",
        offset=0,
        limit=_INVOICE_TABLE_LIMIT,
        today=today,
    )
    has_more = len(invoice_rows) >= _INVOICE_TABLE_LIMIT
    next_url = (
        _build_factures_next_url(
            status="all",
            client_id=None,
            search=None,
            next_offset=_INVOICE_TABLE_LIMIT,
            limit=_INVOICE_TABLE_LIMIT,
        )
        if has_more
        else None
    )

    clients_for_filter = await list_clients_for_filter(db, tenant_id)

    has_n_minus_1 = any(v > 0 for v in monthly_n_minus_1)

    conversion_rate_label = f"{round(conversion_rate * 100)}%" if conversion_rate is not None else None

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "tenant_name": tenant_name,
            "year_n": today.year,
            "year_n_minus_1": today.year - 1,
            "ca_ytd_label": cents_to_eur(ca_ytd_cents),
            "panier_moyen_label": cents_to_eur(panier_moyen_cents) if panier_moyen_cents > 0 else None,
            "conversion_rate_label": conversion_rate_label,
            "objective_label": objective_label,
            "objective_progress_pct": objective_progress_pct,
            # Pour Chart.js : on convertit en euros (cents/100) pour rester lisible
            # côté axe Y. Chart.js formate ensuite la tooltip et les ticks.
            "chart_n_eur": [round(v / 100, 2) for v in monthly_n],
            "chart_n_minus_1_eur": [round(v / 100, 2) for v in monthly_n_minus_1] if has_n_minus_1 else None,
            "chart_objective_eur": [round(v / 100, 2) for v in monthly_obj] if monthly_obj else None,
            "invoice_rows": invoice_rows,
            "invoice_next_url": next_url,
            "clients_for_filter": clients_for_filter,
            "client_stats": client_stats,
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


@router.get("/api/factures", response_class=HTMLResponse)
async def api_factures(
    request: Request,
    status: str | None = None,
    client_id: str | None = None,
    search: str | None = None,
    offset: int = 0,
    limit: int = _INVOICE_TABLE_LIMIT,
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Endpoint HTMX : renvoie un fragment HTML (lignes <tr>) pour le tableau factures.

    Sert deux cas :
      - Click sur un chip / changement de filtre : swap du tbody complet.
      - Scroll qui révèle le sentinel : append du batch suivant.

    Le fragment inclut le sentinel pour le batch suivant si on a touché la
    limite (heuristique simple : si on retourne `limit` lignes, il y en a
    sans doute encore).
    """
    auth = await verify_session(db, session_cookie)
    if auth is None:
        # En HTMX on ne fait pas de redirect — on signale juste l'auth perdue.
        return Response(status_code=401)
    tenant_id, _user_id = auth

    status_filter = _normalize_status_filter(status)
    safe_limit = max(1, min(limit, _INVOICE_TABLE_LIMIT * 4))
    safe_offset = max(0, offset)
    search_norm = (search or "").strip() or None
    client_norm = (client_id or "").strip() or None

    today = date.today()
    rows = await list_invoices(
        db,
        tenant_id,
        status=status_filter,
        client_qonto_id=client_norm,
        search=search_norm,
        offset=safe_offset,
        limit=safe_limit,
        today=today,
    )
    has_more = len(rows) >= safe_limit
    next_url = (
        _build_factures_next_url(
            status=status_filter,
            client_id=client_norm,
            search=search_norm,
            next_offset=safe_offset + safe_limit,
            limit=safe_limit,
        )
        if has_more
        else None
    )

    return templates.TemplateResponse(
        request,
        "_factures_rows.html",
        {
            "rows": rows,
            "next_url": next_url,
            "is_first_batch": safe_offset == 0,
        },
    )


router.include_router(account_router)
