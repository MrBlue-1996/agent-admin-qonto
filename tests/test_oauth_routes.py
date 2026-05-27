
import pytest
from sqlalchemy import select

from src.dashboard.auth import COOKIE_NAME, create_session
from src.db import get_db
from src.main import app
from src.models.tenant import Tenant, User
from src.qonto import oauth, routes
from src.qonto.oauth import TokenResponse


@pytest.fixture
def override_db(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield db_session
    app.dependency_overrides.clear()


async def _make_tenant(db, *, with_telegram=None):
    tenant = Tenant(name="Acme")
    db.add(tenant)
    await db.flush()
    user = User(tenant_id=tenant.id, first_name="Alice", telegram_user_id=with_telegram)
    db.add(user)
    await db.commit()
    return tenant, user


async def test_start_with_valid_tk_redirects_to_authorize(client, override_db):
    tenant, _ = await _make_tenant(override_db)
    tk = await routes.create_connect_link(override_db, tenant.id)

    resp = await client.get("/oauth/qonto/start", params={"tk": tk})

    assert resp.status_code == 302
    assert resp.headers["location"] == oauth.build_authorize_url(tk)


async def test_start_with_invalid_tk_shows_error(client, override_db):
    resp = await client.get("/oauth/qonto/start", params={"tk": "does-not-exist"})
    assert resp.status_code == 400


async def test_start_with_session_creates_state_and_redirects(client, override_db):
    tenant, user = await _make_tenant(override_db)
    cookie = await create_session(override_db, tenant.id, user.id)

    resp = await client.get("/oauth/qonto/start", headers={"Cookie": f"{COOKIE_NAME}={cookie}"})

    assert resp.status_code == 302
    assert resp.headers["location"].startswith(oauth.build_authorize_url("").split("?")[0])
    states = (await override_db.execute(select(routes.QontoOAuthState))).scalars().all()
    assert any(s.tenant_id == tenant.id and s.consumed_at is None for s in states)


async def test_start_without_tk_or_session_requires_login(client, override_db):
    resp = await client.get("/oauth/qonto/start")
    assert resp.status_code == 401


async def test_callback_stores_tokens_activates_and_sets_cookie(client, override_db, monkeypatch):
    tenant, user = await _make_tenant(override_db)
    tk = await routes.create_connect_link(override_db, tenant.id)

    async def fake_exchange(code):
        assert code == "the-code"
        return TokenResponse(access_token="acc", refresh_token="ref", expires_in=3600, scope="client.read")

    stored = {}

    async def fake_store(tenant_id, token, subject):
        stored.update(tenant_id=tenant_id, access=token.access_token, subject=subject)

    monkeypatch.setattr(oauth, "exchange_code", fake_exchange)
    monkeypatch.setattr(routes, "store_initial_tokens", fake_store)

    resp = await client.get("/oauth/qonto/callback", params={"code": "the-code", "state": tk})

    assert resp.status_code == 200
    assert stored["tenant_id"] == tenant.id
    assert stored["access"] == "acc"
    assert COOKIE_NAME in resp.headers.get("set-cookie", "")

    refreshed = (await override_db.execute(select(Tenant).where(Tenant.id == tenant.id))).scalar_one()
    assert refreshed.onboarding_step == "active"


async def test_callback_with_invalid_state_is_graceful(client, override_db, monkeypatch):
    async def boom(code):
        raise AssertionError("exchange ne doit pas être appelé sans state valide")

    monkeypatch.setattr(oauth, "exchange_code", boom)
    resp = await client.get("/oauth/qonto/callback", params={"code": "x", "state": "unknown-state"})
    assert resp.status_code == 400


async def test_callback_with_exchange_failure_is_graceful(client, override_db, monkeypatch):
    tenant, _ = await _make_tenant(override_db)
    tk = await routes.create_connect_link(override_db, tenant.id)

    async def fail(code):
        raise oauth.OAuthError("invalid_grant", "bad code")

    monkeypatch.setattr(oauth, "exchange_code", fail)
    resp = await client.get("/oauth/qonto/callback", params={"code": "bad", "state": tk})
    assert resp.status_code == 502  # pas de 500


async def test_callback_state_cannot_be_replayed(client, override_db, monkeypatch):
    tenant, _ = await _make_tenant(override_db)
    tk = await routes.create_connect_link(override_db, tenant.id)

    async def fake_exchange(code):
        return TokenResponse(access_token="acc", refresh_token="ref", expires_in=3600)

    monkeypatch.setattr(oauth, "exchange_code", fake_exchange)
    monkeypatch.setattr(routes, "store_initial_tokens", lambda *a, **k: _noop())

    first = await client.get("/oauth/qonto/callback", params={"code": "c", "state": tk})
    assert first.status_code == 200
    second = await client.get("/oauth/qonto/callback", params={"code": "c", "state": tk})
    assert second.status_code == 400  # state déjà consommé


async def _noop():
    return None
