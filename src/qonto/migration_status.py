"""Vue de suivi de la migration OAuth (Phase 6) — lecture seule.

Classe chaque tenant selon son moyen de connexion à Qonto :
- « migré »          : possède un token OAuth (table ``qonto_oauth_tokens``) ;
- « à migrer »       : pas de token OAuth mais une connexion proxy (ancien système) ;
- « sans connexion » : ni l'un ni l'autre.

Le verrou (« gate ») de la Phase 8 — éteindre Railway — est : aucun tenant
*actif* (abonnement Stripe « active ») ne doit rester sans token OAuth.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.proxy import ProxyConnection
from src.models.qonto_oauth import QontoOAuthToken
from src.models.subscription import Subscription
from src.models.tenant import Tenant


@dataclass
class TenantMigrationRow:
    tenant_id: uuid.UUID
    name: str
    email: str | None
    subscription_status: str | None
    has_oauth_token: bool
    has_proxy_connection: bool
    proxy_is_connected: bool

    @property
    def is_active(self) -> bool:
        return self.subscription_status == "active"

    @property
    def status(self) -> str:
        if self.has_oauth_token:
            return "migré"
        if self.has_proxy_connection:
            return "à migrer"
        return "sans connexion"


@dataclass
class MigrationSummary:
    total: int
    migrated: int
    to_migrate: int
    no_connection: int
    active_without_oauth: int

    @property
    def gate_ok(self) -> bool:
        """La Phase 8 peut s'enclencher quand aucun tenant actif n'est sans OAuth."""
        return self.active_without_oauth == 0


async def get_migration_status(db: AsyncSession) -> list[TenantMigrationRow]:
    """Une ligne par tenant, avec son état de connexion Qonto.

    Les jointures sont en ``outer`` et les trois tables liées ont ``tenant_id``
    unique, donc aucun tenant n'est dupliqué.
    """
    stmt = (
        select(
            Tenant.id,
            Tenant.name,
            Tenant.email,
            Subscription.status,
            QontoOAuthToken.id,
            ProxyConnection.id,
            ProxyConnection.is_connected,
        )
        .join(Subscription, Subscription.tenant_id == Tenant.id, isouter=True)
        .join(QontoOAuthToken, QontoOAuthToken.tenant_id == Tenant.id, isouter=True)
        .join(ProxyConnection, ProxyConnection.tenant_id == Tenant.id, isouter=True)
        .order_by(Tenant.name)
    )
    rows = (await db.execute(stmt)).all()
    return [
        TenantMigrationRow(
            tenant_id=r[0],
            name=r[1],
            email=r[2],
            subscription_status=r[3],
            has_oauth_token=r[4] is not None,
            has_proxy_connection=r[5] is not None,
            proxy_is_connected=bool(r[6]),
        )
        for r in rows
    ]


def summarize(rows: list[TenantMigrationRow]) -> MigrationSummary:
    return MigrationSummary(
        total=len(rows),
        migrated=sum(1 for r in rows if r.has_oauth_token),
        to_migrate=sum(1 for r in rows if not r.has_oauth_token and r.has_proxy_connection),
        no_connection=sum(1 for r in rows if not r.has_oauth_token and not r.has_proxy_connection),
        active_without_oauth=sum(1 for r in rows if r.is_active and not r.has_oauth_token),
    )
