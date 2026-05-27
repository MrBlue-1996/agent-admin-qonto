"""Tests pour l'inscription web (Phase 5.1).

POST /signup crée un compte (Tenant + User sans Telegram) et lance le Checkout
Stripe. Le success_url enchaîne directement sur la connexion Qonto (choix produit
« Direct vers Qonto »).
"""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from src.db import get_db
from src.main import app
from src.models.qonto_oauth import QontoOAuthState
from src.models.tenant import Tenant, User
from src.security.tokens import hash_token

pytestmark = pytest.mark.asyncio


@pytest.fixture
def override_db(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield db_session
    app.dependency_overrides.clear()


async def test_signup_creates_account_and_redirects_to_checkout(client, override_db, monkeypatch):
    from src.config import settings as cfg

    monkeypatch.setattr(cfg, "webhook_base_url", "https://bot.example")

    with patch(
        "src.web.signup.create_checkout_session",
        new=AsyncMock(return_value="https://checkout.stripe.com/pay/cs_x"),
    ) as mock_checkout:
        resp = await client.post(
            "/signup",
            data={
                "email": "boss@acme.fr",
                "company": "Acme SARL",
                "nom": "Dupont",
                "prenom": "Alice",
                "telephone": "0600000000",
                "adresse": "1 rue de Paris",
            },
        )

    assert resp.status_code == 303
    assert resp.headers["location"] == "https://checkout.stripe.com/pay/cs_x"

    # Compte créé avec l'identité web, sans User Telegram.
    tenant = (await override_db.execute(select(Tenant).where(Tenant.email == "boss@acme.fr"))).scalar_one()
    assert tenant.company == "Acme SARL"
    assert tenant.nom == "Dupont"
    assert tenant.prenom == "Alice"
    assert tenant.telephone == "0600000000"
    assert tenant.adresse == "1 rue de Paris"
    assert tenant.onboarding_step == "new"

    user = (await override_db.execute(select(User).where(User.tenant_id == tenant.id))).scalar_one()
    assert user.telegram_user_id is None

    # Checkout lancé pour ce tenant, success_url → connexion Qonto avec un tk.
    mock_checkout.assert_awaited_once()
    kwargs = mock_checkout.await_args.kwargs
    assert kwargs["tenant_id"] == tenant.id
    assert kwargs["success_url"].startswith("https://bot.example/oauth/qonto/start?tk=")

    tk = kwargs["success_url"].split("tk=", 1)[1]
    state = (
        await override_db.execute(select(QontoOAuthState).where(QontoOAuthState.state_hash == hash_token(tk)))
    ).scalar_one()
    assert state.tenant_id == tenant.id


async def test_signup_optional_fields_omitted(client, override_db, monkeypatch):
    from src.config import settings as cfg

    monkeypatch.setattr(cfg, "webhook_base_url", "https://bot.example")

    with patch(
        "src.web.signup.create_checkout_session",
        new=AsyncMock(return_value="https://checkout.stripe.com/pay/cs_y"),
    ):
        resp = await client.post(
            "/signup",
            data={"email": "solo@acme.fr", "company": "Solo", "nom": "Martin", "prenom": "Bob"},
        )

    assert resp.status_code == 303
    tenant = (await override_db.execute(select(Tenant).where(Tenant.email == "solo@acme.fr"))).scalar_one()
    assert tenant.telephone is None
    assert tenant.adresse is None


async def test_signup_requires_core_fields(client, override_db):
    # Missing company/nom/prenom → FastAPI form validation rejects with 422.
    resp = await client.post("/signup", data={"email": "x@y.fr"})
    assert resp.status_code == 422
