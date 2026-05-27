"""Phase 6 — envoyer le lien « Connecter mon compte Qonto » aux clients à migrer.

Sélectionne les tenants à migrer — abonnement Stripe « active », **sans** token
OAuth, et joignables sur Telegram (``telegram_user_id`` renseigné) — et leur envoie
le lien de connexion OAuth (bouton « Connecter mon compte Qonto »).

Sécurité : **dry-run par défaut**. Sans ``--send``, le script se contente de lister
les destinataires : il ne crée aucun lien et n'envoie aucun message (aucune écriture
en base). Avec ``--send``, il génère pour chaque client un lien à usage unique
(``create_connect_link``, valable 7 jours) et envoie le message Telegram.

Usage :
    python -m scripts.phase6_send_connect_links                          # dry-run, tous éligibles
    python -m scripts.phase6_send_connect_links --names "Yannick,Yarma"  # dry-run, ciblé
    python -m scripts.phase6_send_connect_links --send --names "Yannick,Yarma"  # envoi réel ciblé
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup

from src.config import settings
from src.db import async_session_factory
from src.models.qonto_oauth import QontoOAuthToken
from src.models.subscription import Subscription
from src.models.tenant import Tenant, User

# Message adapté à un client déjà actif (migration depuis l'ancien relais),
# rassurant sur l'absence de coupure. Différent du « Dernière étape… » du signup.
MIGRATION_TEXT = (
    "Petite évolution côté Qonto : on passe à une connexion directe et sécurisée "
    "à ton compte (fini l'ancien relais), sans aucune coupure de service. "
    "Clique pour reconnecter en 30 secondes."
)
BUTTON_LABEL = "Connecter mon compte Qonto"


@dataclass
class Recipient:
    tenant_id: uuid.UUID
    name: str
    telegram_user_id: int


async def eligible_recipients(
    session: AsyncSession, names: list[str] | None = None
) -> list[Recipient]:
    """Tenants à migrer : actif + sans OAuth + joignable Telegram. Un par tenant."""
    stmt = (
        select(Tenant.id, Tenant.name, User.telegram_user_id)
        .join(Subscription, Subscription.tenant_id == Tenant.id)
        .join(User, User.tenant_id == Tenant.id)
        .join(QontoOAuthToken, QontoOAuthToken.tenant_id == Tenant.id, isouter=True)
        .where(Subscription.status == "active")
        .where(QontoOAuthToken.id.is_(None))
        .where(User.telegram_user_id.is_not(None))
        .order_by(Tenant.name)
    )
    rows = (await session.execute(stmt)).all()

    # Dédoublonnage : un seul envoi par tenant même s'il a plusieurs users liés.
    by_tenant: dict[uuid.UUID, Recipient] = {}
    for tenant_id, name, telegram_user_id in rows:
        if tenant_id not in by_tenant:
            by_tenant[tenant_id] = Recipient(tenant_id, name, telegram_user_id)
    recipients = list(by_tenant.values())

    if names:
        wanted = {n.strip().lower() for n in names if n.strip()}
        recipients = [r for r in recipients if r.name.lower() in wanted]
    return recipients


async def send_connect_link(bot: Bot, session: AsyncSession, recipient: Recipient) -> None:
    """Génère un lien à usage unique et envoie le message + bouton sur Telegram."""
    # Import tardif : routes.py tire FastAPI & co — inutile en dry-run.
    from src.qonto.routes import create_connect_link

    code = await create_connect_link(session, recipient.tenant_id)
    url = f"{settings.webhook_base_url}/oauth/qonto/start?tk={code}"
    button = InlineKeyboardMarkup([[InlineKeyboardButton(BUTTON_LABEL, url=url)]])
    await bot.send_message(
        chat_id=recipient.telegram_user_id, text=MIGRATION_TEXT, reply_markup=button
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description="Phase 6 — envoi des liens de connexion OAuth.")
    parser.add_argument(
        "--send", action="store_true", help="Envoie réellement (sinon : dry-run, rien envoyé)."
    )
    parser.add_argument(
        "--names", default="", help="Noms de tenants séparés par des virgules (sinon : tous éligibles)."
    )
    args = parser.parse_args()
    names = args.names.split(",") if args.names.strip() else None

    async with async_session_factory() as session:
        recipients = await eligible_recipients(session, names)

        scope = f" parmi {names}" if names else ""
        if not recipients:
            print(f"Aucun client à migrer{scope} (actif, sans OAuth, joignable Telegram).")
            return

        mode = "ENVOI RÉEL" if args.send else "DRY-RUN (rien envoyé)"
        print(f"{mode} — {len(recipients)} destinataire(s){scope} :")
        for r in recipients:
            print(f"  - {r.name}  (telegram_user_id={r.telegram_user_id})")

        if not args.send:
            print("\nAucun lien créé, aucun message envoyé.")
            print("Pour envoyer : relance avec --send (ajoute --names pour cibler).")
            return

        bot = Bot(token=settings.telegram_bot_token)
        async with bot:
            for r in recipients:
                await send_connect_link(bot, session, r)
                print(f"  ✓ Lien envoyé à {r.name}")
        print("Terminé.")


if __name__ == "__main__":
    asyncio.run(main())
