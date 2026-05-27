"""Suivi de la migration Qonto OAuth (Phase 6) — lecture seule.

Affiche, pour chaque tenant, s'il est déjà connecté en OAuth (« migré »),
encore sur l'ancien système proxy (« à migrer »), ou sans connexion. Ne modifie
rien : peut tourner sans risque en local comme sur le VPS de prod.

Usage : python -m scripts.phase6_migration_status
"""

import asyncio

from src.db import async_session_factory
from src.qonto.migration_status import get_migration_status, summarize


def _proxy_label(has_proxy: bool, connected: bool) -> str:
    if not has_proxy:
        return "non"
    return "oui (connecté)" if connected else "oui (déconnecté)"


async def main() -> None:
    async with async_session_factory() as session:
        rows = await get_migration_status(session)
        summary = summarize(rows)

    print("Suivi migration Qonto OAuth — Phase 6")
    print("=" * 60)

    if not rows:
        print("Aucun tenant en base.")
        return

    header = f"{'STATUT':<16}{'NOM':<26}{'EMAIL':<28}{'ABONNEMENT':<12}{'OAUTH':<7}PROXY"
    print(header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r.status:<16}"
            f"{r.name[:25]:<26}"
            f"{(r.email or '—')[:27]:<28}"
            f"{(r.subscription_status or '—'):<12}"
            f"{('oui' if r.has_oauth_token else 'non'):<7}"
            f"{_proxy_label(r.has_proxy_connection, r.proxy_is_connected)}"
        )

    print()
    print(
        f"Résumé : {summary.total} tenants — {summary.migrated} migré(s), "
        f"{summary.to_migrate} à migrer, {summary.no_connection} sans connexion."
    )
    print(f"Tenants actifs encore sans OAuth : {summary.active_without_oauth}.")
    if summary.gate_ok:
        print("Verrou Phase 8 (éteindre Railway) : OUVERT — tous les clients actifs sont migrés.")
    else:
        print("Verrou Phase 8 (éteindre Railway) : FERMÉ — il reste des clients actifs à migrer.")


if __name__ == "__main__":
    asyncio.run(main())
