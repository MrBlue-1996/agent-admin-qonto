import json
import uuid

import pytest

from src.agent.context import build_context
from src.models.conversation import ConversationMessage
from src.models.tenant_profile import TenantProfile


@pytest.mark.asyncio
async def test_build_context_returns_last_10(db_session):
    tenant_id = uuid.uuid4()

    for i in range(15):
        db_session.add(
            ConversationMessage(
                tenant_id=tenant_id,
                role="user" if i % 2 == 0 else "assistant",
                content=f"message {i}",
            )
        )
    await db_session.commit()

    result = await build_context(db_session, tenant_id)

    assert len(result) == 10
    assert result[0]["content"] == "message 5"
    assert result[-1]["content"] == "message 14"
    for entry in result:
        assert "role" in entry
        assert "content" in entry


@pytest.mark.asyncio
async def test_build_context_empty_tenant(db_session):
    tenant_id = uuid.uuid4()

    result = await build_context(db_session, tenant_id)

    assert result == []


@pytest.mark.asyncio
async def test_build_context_injects_profile(db_session):
    tenant_id = uuid.uuid4()
    profile_data = {"sector": "SaaS", "employees": 12}

    db_session.add(TenantProfile(tenant_id=tenant_id, profile_json=profile_data))
    db_session.add(
        ConversationMessage(tenant_id=tenant_id, role="user", content="hello")
    )
    await db_session.commit()

    result = await build_context(db_session, tenant_id)

    assert result[0]["role"] == "system"
    assert json.dumps(profile_data) in result[0]["content"]
    assert result[-1]["content"] == "hello"


@pytest.mark.asyncio
async def test_build_context_no_profile(db_session):
    tenant_id = uuid.uuid4()

    db_session.add(
        ConversationMessage(tenant_id=tenant_id, role="user", content="hello")
    )
    await db_session.commit()

    result = await build_context(db_session, tenant_id)

    assert all(m["role"] != "system" or "Profil business" not in m["content"] for m in result)
    assert result[-1]["content"] == "hello"


@pytest.mark.asyncio
async def test_build_context_profile_without_json(db_session):
    tenant_id = uuid.uuid4()

    db_session.add(TenantProfile(tenant_id=tenant_id, profile_json=None))
    db_session.add(
        ConversationMessage(tenant_id=tenant_id, role="user", content="hello")
    )
    await db_session.commit()

    result = await build_context(db_session, tenant_id)

    assert all(m["role"] != "system" or "Profil business" not in m["content"] for m in result)
