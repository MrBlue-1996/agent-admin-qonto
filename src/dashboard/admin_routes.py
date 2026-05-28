"""Routes admin du dashboard — page consommation tokens IA + login dédié.

Préfixe `/dashboard/admin/*`. Auth : email + mot de passe (cf. admin_auth.py),
session via cookie `gary_admin_session`. Distincte de l'auth dashboard client.
"""

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Cookie, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.admin_auth import (
    ADMIN_COOKIE_NAME,
    ADMIN_SESSION_TTL,
    authenticate_admin,
    create_admin_session,
    delete_admin_session,
    require_admin,
)
from src.dashboard.admin_kpis import (
    cache_hit_pct_for_tenant_agent_loop_tool,
    cost_per_tenant_for_month,
    current_month,
    daily_costs_for_tenant,
    monthly_costs,
    monthly_costs_for_tenant,
    previous_month,
    total_cost_eur_for_month,
    total_cost_eur_for_month_for_tenant,
)
from src.dashboard.admin_kpis_format import (
    fr_eur,
    fr_month_label,
    humanize_tokens,
    variation_label,
)
from src.db import get_db
from src.models.tenant import Tenant

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
templates.env.globals["fr_eur"] = fr_eur
templates.env.globals["fr_month_label"] = fr_month_label
templates.env.globals["humanize_tokens"] = humanize_tokens

router = APIRouter(prefix="/dashboard/admin")


async def _admin_or_login_redirect(
    db: AsyncSession,
    cookie_token: str | None,
) -> Response | None:
    """Retourne une RedirectResponse vers /admin/login si pas authentifié, sinon None.

    On garde une signature qui retourne `Response | None` plutôt que de lever
    une exception : ça évite que la 401 par défaut de FastAPI s'affiche en
    JSON moche, et redirige vers le formulaire de login proprement.
    """
    try:
        await require_admin(db, cookie_token)
        return None
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse(url="/dashboard/admin/login", status_code=302)
        raise


# ─── Login / logout ────────────────────────────────────────────────────────


@router.get("/login", response_class=HTMLResponse)
async def admin_login_form(
    request: Request,
    error: str | None = None,
) -> Response:
    return templates.TemplateResponse(
        request,
        "admin_login.html",
        {"error": error},
    )


@router.post("/login")
async def admin_login_submit(
    email: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ok = await authenticate_admin(email, password)
    if not ok:
        # Anti-énumération : pas de leak « email connu / inconnu », message générique.
        return RedirectResponse(url="login?error=invalid", status_code=303)

    plaintext = await create_admin_session(db)
    response = RedirectResponse(url="tokens", status_code=303)
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=plaintext,
        max_age=int(ADMIN_SESSION_TTL.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/logout")
async def admin_logout(
    cookie_token: str | None = Cookie(default=None, alias=ADMIN_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await delete_admin_session(db, cookie_token)
    response = RedirectResponse(url="login", status_code=302)
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/")
    return response


# ─── Pages admin ──────────────────────────────────────────────────────────


@router.get("/tokens", response_class=HTMLResponse)
async def admin_tokens(
    request: Request,
    cookie_token: str | None = Cookie(default=None, alias=ADMIN_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    redirect = await _admin_or_login_redirect(db, cookie_token)
    if redirect is not None:
        return redirect

    cur_y, cur_m = current_month()
    prev_y, prev_m = previous_month(cur_y, cur_m)

    cost_current = await total_cost_eur_for_month(db, cur_y, cur_m)
    cost_previous = await total_cost_eur_for_month(db, prev_y, prev_m)
    delta_label = variation_label(cost_current, cost_previous)

    months = await monthly_costs(db, n_months=12)
    # Le chart affiche les tokens *facturés* (input + output) — pas les replays
    # du cache, qui gonflent artificiellement le compte sans représenter de
    # nouvelle consommation utile.
    chart_data = [(fr_month_label(m.year, m.month), m.billable_tokens, m.cost_eur) for m in months]
    chart_tokens = [m.billable_tokens for m in months]
    chart_max_tokens = max(chart_tokens) if chart_tokens else 0

    rows = await cost_per_tenant_for_month(db, cur_y, cur_m)
    total_billable = sum(r.billable_tokens for r in rows)
    total_cache = sum(r.cache_write_tokens + r.cache_read_tokens for r in rows)

    return templates.TemplateResponse(
        request,
        "admin_tokens.html",
        {
            "current_month_label": fr_month_label(cur_y, cur_m),
            "previous_month_label": fr_month_label(prev_y, prev_m),
            "cost_current": cost_current,
            "cost_previous": cost_previous,
            "delta_label": delta_label,
            "chart_data": chart_data,
            "chart_tokens": chart_tokens,
            "chart_max_tokens": chart_max_tokens,
            "rows": rows,
            "total_billable": total_billable,
            "total_cache": total_cache,
        },
    )


@router.get("/tokens/{tenant_id_str}", response_class=HTMLResponse)
async def admin_tokens_detail(
    tenant_id_str: str,
    request: Request,
    cookie_token: str | None = Cookie(default=None, alias=ADMIN_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    redirect = await _admin_or_login_redirect(db, cookie_token)
    if redirect is not None:
        return redirect

    try:
        tenant_uuid = uuid.UUID(tenant_id_str)
    except ValueError:
        raise HTTPException(status_code=404, detail="Tenant invalide.") from None

    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_uuid))).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant introuvable.")

    cur_y, cur_m = current_month()
    cost_current = await total_cost_eur_for_month_for_tenant(db, tenant_uuid, cur_y, cur_m)
    daily = await daily_costs_for_tenant(db, tenant_uuid, cur_y, cur_m)
    months = await monthly_costs_for_tenant(db, tenant_uuid, n_months=12)
    cache_hit_pct = await cache_hit_pct_for_tenant_agent_loop_tool(db, tenant_uuid, cur_y, cur_m)

    daily_max_tokens = max((d.billable_tokens for d in daily), default=0)

    return templates.TemplateResponse(
        request,
        "admin_tokens_detail.html",
        {
            "tenant_name": tenant.name,
            "tenant_id": str(tenant_uuid),
            "current_month_label": fr_month_label(cur_y, cur_m),
            "cost_current": cost_current,
            "daily": daily,
            "daily_max_tokens": daily_max_tokens,
            "months": list(reversed(months)),
            "cache_hit_pct": cache_hit_pct,
        },
    )
