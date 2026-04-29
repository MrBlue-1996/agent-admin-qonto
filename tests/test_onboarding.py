import pytest
from src.telegram.auth import get_or_create_tenant


@pytest.mark.asyncio
async def test_new_tenant_has_onboarding_step_new(db_session):
    tenant, user = await get_or_create_tenant(db_session, telegram_user_id=99999, first_name="Onboard")
    assert tenant.onboarding_step == "new"
