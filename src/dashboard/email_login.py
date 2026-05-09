"""Fallback email magic link : « Je n'ai pas accès au chat ».

Le freelance saisit son email Stripe sur la page login → on retrouve les
comptes correspondants côté Stripe → pour chaque user lié on crée un magic
link et on l'envoie par email. Pareil au bot Telegram : magic link à usage
unique, valable 5 minutes.

Anti-énumération : on renvoie TOUJOURS le même message côté UI, qu'on ait
trouvé un compte ou pas. Pas de leak « cet email existe / n'existe pas ».
"""

import asyncio
import logging

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.dashboard.auth import create_magic_link
from src.email.sender import EmailSender
from src.models.subscription import Subscription
from src.models.tenant import User

logger = logging.getLogger(__name__)

stripe.api_key = settings.stripe_secret_key

_STRIPE_LIST_LIMIT = 10
_EMAIL_SUBJECT = "Ton lien de connexion au dashboard Gary"


def _build_email_body(magic_url: str) -> str:
    return (
        "Voici ton lien de connexion au dashboard Gary :\n\n"
        f"{magic_url}\n\n"
        "Ce lien est valable 5 minutes et à usage unique.\n"
        "Si tu n'as pas demandé ce lien, ignore simplement ce message."
    )


async def _stripe_customers_by_email(email: str) -> list[str]:
    """Renvoie la liste des `stripe_customer_id` correspondant à cet email.

    L'appel `stripe.Customer.list` est synchrone — on l'isole dans un
    `asyncio.to_thread` pour ne pas bloquer la boucle.
    """

    def _call() -> list[str]:
        try:
            res = stripe.Customer.list(email=email, limit=_STRIPE_LIST_LIMIT)
        except stripe.error.StripeError:
            logger.exception("stripe.Customer.list failed for email lookup")
            return []
        return [c.id for c in res.data] if res and res.data else []

    return await asyncio.to_thread(_call)


async def _users_for_customer_ids(db: AsyncSession, customer_ids: list[str]) -> list[User]:
    """Retrouve les users (1 par user lié à un tenant qui a un de ces customers Stripe)."""
    if not customer_ids:
        return []
    subs = (
        (await db.execute(select(Subscription).where(Subscription.stripe_customer_id.in_(customer_ids))))
        .scalars()
        .all()
    )
    if not subs:
        return []
    tenant_ids = list({sub.tenant_id for sub in subs})
    users = (await db.execute(select(User).where(User.tenant_id.in_(tenant_ids)))).scalars().all()
    return list(users)


async def send_magic_link_via_email(
    db: AsyncSession,
    email: str,
    sender: EmailSender,
) -> int:
    """Envoie un magic link à l'email s'il correspond à un compte Stripe connu.

    Retourne le nombre d'emails envoyés (0 si email inconnu, 1+ s'il y a un
    compte). L'appelant ne doit PAS exposer cette valeur à l'utilisateur :
    on lui renvoie toujours le même message pour éviter l'énumération.
    """
    email_norm = (email or "").strip().lower()
    if not email_norm or "@" not in email_norm:
        return 0

    customer_ids = await _stripe_customers_by_email(email_norm)
    if not customer_ids:
        logger.info("email login: no stripe customer for email=%s", email_norm)
        return 0

    users = await _users_for_customer_ids(db, customer_ids)
    if not users:
        logger.info("email login: stripe match but no linked user (orphaned customer)")
        return 0

    sent = 0
    for user in users:
        try:
            magic_url = await create_magic_link(db, user.tenant_id, user.id)
            ok = await sender.send(
                to=email_norm,
                subject=_EMAIL_SUBJECT,
                text=_build_email_body(magic_url),
            )
            if ok:
                sent += 1
        except Exception:
            logger.exception("email login: failed to send for user=%s", user.id)
    return sent
