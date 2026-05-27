import pytest

from src.models.tenant import Tenant, User
from src.telegram.auth import get_tenant_for_telegram


@pytest.mark.asyncio
async def test_unknown_telegram_returns_none(db_session):
    # Web-first: Telegram no longer creates accounts. A stranger gets None.
    assert await get_tenant_for_telegram(db_session, telegram_user_id=12345) is None


@pytest.mark.asyncio
async def test_existing_account_is_returned(db_session):
    tenant = Tenant(name="Test")
    db_session.add(tenant)
    await db_session.flush()
    user = User(telegram_user_id=12345, first_name="Test", tenant_id=tenant.id)
    db_session.add(user)
    await db_session.commit()

    resolved = await get_tenant_for_telegram(db_session, telegram_user_id=12345)
    assert resolved is not None
    found_tenant, found_user = resolved
    assert found_tenant.id == tenant.id
    assert found_user.telegram_user_id == 12345
