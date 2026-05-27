"""Tests de la vue de suivi de la migration OAuth (Phase 6)."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from src.models.proxy import ProxyConnection
from src.models.qonto_oauth import QontoOAuthToken
from src.models.subscription import Subscription
from src.models.tenant import Tenant
from src.qonto.migration_status import (
    get_migration_status,
    summarize,
)


def _tenant(name: str, email: str | None = None) -> Tenant:
    return Tenant(id=uuid.uuid4(), name=name, email=email)


def _oauth_token(tenant_id: uuid.UUID) -> QontoOAuthToken:
    return QontoOAuthToken(
        tenant_id=tenant_id,
        access_token_encrypted="enc-access",
        refresh_token_encrypted="enc-refresh",
        access_token_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


def _proxy(tenant_id: uuid.UUID, *, connected: bool) -> ProxyConnection:
    return ProxyConnection(
        tenant_id=tenant_id,
        shared_token_hash="hash",
        is_connected=connected,
    )


def _subscription(tenant_id: uuid.UUID, status: str) -> Subscription:
    return Subscription(
        tenant_id=tenant_id,
        stripe_customer_id="cus_x",
        stripe_subscription_id="sub_x",
        plan="solo",
        status=status,
    )


@pytest.fixture
async def seeded(db_session):
    """4 tenants couvrant les cas : migré / à migrer / sans connexion / proxy mais inactif."""
    migre = _tenant("Alpha migré", "alpha@example.com")
    a_migrer = _tenant("Bravo à migrer", "bravo@example.com")
    sans = _tenant("Charlie sans connexion")
    proxy_inactif = _tenant("Delta proxy inactif")

    for t in (migre, a_migrer, sans, proxy_inactif):
        db_session.add(t)

    # Alpha : token OAuth + abonnement actif -> migré
    db_session.add(_oauth_token(migre.id))
    db_session.add(_subscription(migre.id, "active"))
    # Bravo : proxy connecté + actif, pas d'OAuth -> à migrer, et bloque le gate
    db_session.add(_proxy(a_migrer.id, connected=True))
    db_session.add(_subscription(a_migrer.id, "active"))
    # Charlie : rien du tout, pas d'abonnement -> sans connexion
    # Delta : proxy mais abonnement annulé -> à migrer mais NE bloque PAS le gate
    db_session.add(_proxy(proxy_inactif.id, connected=False))
    db_session.add(_subscription(proxy_inactif.id, "canceled"))

    await db_session.commit()
    return {"migre": migre, "a_migrer": a_migrer, "sans": sans, "proxy_inactif": proxy_inactif}


async def test_get_migration_status_classifies_each_tenant(db_session, seeded):
    rows = await get_migration_status(db_session)
    by_id = {r.tenant_id: r for r in rows}

    assert by_id[seeded["migre"].id].status == "migré"
    assert by_id[seeded["migre"].id].has_oauth_token is True

    assert by_id[seeded["a_migrer"].id].status == "à migrer"
    assert by_id[seeded["a_migrer"].id].has_oauth_token is False
    assert by_id[seeded["a_migrer"].id].has_proxy_connection is True
    assert by_id[seeded["a_migrer"].id].proxy_is_connected is True

    assert by_id[seeded["sans"].id].status == "sans connexion"
    assert by_id[seeded["sans"].id].has_proxy_connection is False

    assert by_id[seeded["proxy_inactif"].id].status == "à migrer"
    assert by_id[seeded["proxy_inactif"].id].is_active is False


async def test_summarize_counts_and_gate_blocked(db_session, seeded):
    rows = await get_migration_status(db_session)
    summary = summarize(rows)

    assert summary.total == 4
    assert summary.migrated == 1
    assert summary.to_migrate == 2
    assert summary.no_connection == 1
    # Seul Bravo est actif sans OAuth -> 1, donc le gate Phase 8 est fermé.
    assert summary.active_without_oauth == 1
    assert summary.gate_ok is False


async def test_gate_open_when_all_active_tenants_have_oauth(db_session):
    """Le gate Phase 8 s'ouvre quand aucun tenant actif n'est sans token OAuth."""
    actif_migre = _tenant("Actif migré")
    inactif_proxy = _tenant("Inactif sur proxy")
    db_session.add(actif_migre)
    db_session.add(inactif_proxy)
    db_session.add(_oauth_token(actif_migre.id))
    db_session.add(_subscription(actif_migre.id, "active"))
    db_session.add(_proxy(inactif_proxy.id, connected=False))
    db_session.add(_subscription(inactif_proxy.id, "canceled"))
    await db_session.commit()

    summary = summarize(await get_migration_status(db_session))

    assert summary.active_without_oauth == 0
    assert summary.gate_ok is True
