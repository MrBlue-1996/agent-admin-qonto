"""Inscription web — POST /signup crée un compte puis lance le Checkout Stripe."""

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.billing.stripe_checkout import create_checkout_session
from src.config import settings
from src.db import get_db
from src.models.tenant import Tenant, User
from src.qonto.routes import create_connect_link

router = APIRouter(tags=["web"])


@router.post("/signup")
async def signup(
    email: str = Form(...),
    company: str = Form(...),
    nom: str = Form(...),
    prenom: str = Form(...),
    telephone: str | None = Form(default=None),
    adresse: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Crée Tenant + User (sans Telegram) puis lance le Checkout Stripe.

    Le success_url enchaîne directement sur la connexion Qonto (choix produit
    « Direct vers Qonto ») via un lien `tk` à usage unique. Telegram se reliera
    plus tard depuis le dashboard.
    """
    tenant = Tenant(
        name=company,
        company=company,
        email=email,
        nom=nom,
        prenom=prenom,
        telephone=telephone,
        adresse=adresse,
    )
    db.add(tenant)
    await db.flush()
    db.add(User(tenant_id=tenant.id, first_name=prenom, telegram_user_id=None))
    await db.commit()

    tk = await create_connect_link(db, tenant.id)
    success_url = f"{settings.webhook_base_url}/oauth/qonto/start?tk={tk}"

    checkout_url = await create_checkout_session(tenant_id=tenant.id, plan="solo", db=db, success_url=success_url)
    return RedirectResponse(url=checkout_url, status_code=303)
