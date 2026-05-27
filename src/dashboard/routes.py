"""Routes FastAPI du dashboard — montées sous /dashboard/*.

En prod, Caddy expose `dashboard.bot.yannick.tech` qui réécrit vers /dashboard/* sur l'app.
En direct (`bot.yannick.tech/dashboard/`), les mêmes routes répondent — utile pour debug.
"""

import logging
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote as url_quote

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings as app_settings
from src.dashboard.auth import (
    COOKIE_NAME,
    SESSION_TTL,
    consume_magic_link,
    create_session,
    delete_session,
    verify_session,
)
from src.dashboard.email_login import send_magic_link_via_email
from src.dashboard.invoices import (
    ALLOWED_STATUS_FILTERS,
    list_clients_for_filter,
    list_invoices,
)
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
from src.dashboard.sync import sync_full
from src.db import async_session_factory, get_db
from src.email.sender import get_email_sender
from src.models.dashboard import (
    DashboardSettings,
    DashboardSyncState,
    InvoiceSnapshot,
)
from src.models.tenant import Tenant
from src.telegram.linking import create_link_code

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"
STATIC_DIR.mkdir(exist_ok=True)
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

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


_INVOICE_TABLE_LIMIT = 50


def _build_factures_next_url(
    *,
    status: str,
    client_id: str | None,
    search: str | None,
    next_offset: int,
    limit: int,
) -> str:
    """URL du sentinel HTMX pour le prochain batch — préserve les filtres actuels."""
    params: list[tuple[str, str]] = [("status", status)]
    if client_id:
        params.append(("client_id", client_id))
    if search:
        params.append(("search", search))
    params.append(("offset", str(next_offset)))
    params.append(("limit", str(limit)))
    query = "&".join(f"{k}={url_quote(v, safe='')}" for k, v in params)
    return f"api/factures?{query}"


def _normalize_status_filter(raw: str | None) -> str:
    """Sanitize le param `status` : tout ce qui n'est pas dans la whitelist
    retombe sur 'all'. Évite les injections et les valeurs farfelues.
    """
    if raw and raw in ALLOWED_STATUS_FILTERS:
        return raw
    return "all"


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


@router.get("/connect-telegram")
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


def _eur_str_to_cents(raw: str | None) -> int | None:
    """Convertit la saisie utilisateur ('12 500', '12500.50', '12,5k', '') en cents.

    Retourne None si vide ou non parsable. On accepte espaces, virgule décimale
    française, point, et le préfixe '€'. Les saisies négatives sont coupées à 0.
    """
    if raw is None:
        return None
    cleaned = raw.replace("€", "").replace(" ", "").replace(",", ".").strip()
    if not cleaned:
        return None
    try:
        eur = float(cleaned)
    except ValueError:
        return None
    if eur < 0:
        return 0
    return int(round(eur * 100))


@router.get("/reglages", response_class=HTMLResponse)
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


@router.post("/reglages")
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


@router.get("/login", response_class=HTMLResponse)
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


@router.post("/login/email")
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
