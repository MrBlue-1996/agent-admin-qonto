from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.tenant import Tenant, User


async def get_tenant_for_telegram(
    session: AsyncSession,
    telegram_user_id: int,
) -> tuple[Tenant, User] | None:
    """Retrouve le compte relié à ce Telegram, ou None s'il n'existe pas.

    Web-first : les comptes naissent sur le site (Tenant + User sans Telegram).
    Telegram ne crée plus de tenant ; il se contente de retrouver un compte déjà
    relié via `/start <code>`. Un inconnu qui arrive par Telegram reçoit None et
    sera invité à s'inscrire sur le site.
    """
    user = (
        await session.execute(select(User).where(User.telegram_user_id == telegram_user_id))
    ).scalar_one_or_none()
    if user is None:
        return None
    tenant = (await session.execute(select(Tenant).where(Tenant.id == user.tenant_id))).scalar_one()
    return tenant, user
