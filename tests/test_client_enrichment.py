import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from src.agent.client_enrichment import enrich_client_context_from_conversation
from src.models.client_context import ClientContext

TENANT_ID = uuid.uuid4()

MESSAGES = [
    {"role": "user", "content": "Envoie la facture a Dupont Construction"},
    {"role": "assistant", "content": "Facture envoyee a Dupont Construction."},
]


def _haiku_response(payload: dict) -> MagicMock:
    text_block = MagicMock()
    text_block.text = json.dumps(payload)
    resp = MagicMock()
    resp.content = [text_block]
    return resp


def _mock_anthropic(return_payload: dict) -> MagicMock:
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=_haiku_response(return_payload))
    return mock_client


@pytest.mark.asyncio
async def test_haiku_identifies_client_and_extracts_facts(db_session):
    payload = {"client_name": "Dupont Construction", "facts": {"sector": "BTP"}}
    mock_client = _mock_anthropic(payload)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(
        select(ClientContext).where(ClientContext.tenant_id == TENANT_ID)
    )
    ctx = result.scalar_one()
    assert ctx.client_name == "Dupont Construction"
    assert ctx.context_json == {"sector": "BTP"}


@pytest.mark.asyncio
async def test_facts_merged_into_existing_context(db_session):
    existing = ClientContext(
        tenant_id=TENANT_ID,
        client_name="Dupont Construction",
        context_json={"sector": "BTP"},
    )
    db_session.add(existing)
    await db_session.commit()

    payload = {"client_name": "Dupont Construction", "facts": {"payment": "30 jours"}}
    mock_client = _mock_anthropic(payload)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(
        select(ClientContext).where(ClientContext.tenant_id == TENANT_ID)
    )
    ctx = result.scalar_one()
    assert ctx.context_json == {"sector": "BTP", "payment": "30 jours"}


@pytest.mark.asyncio
async def test_no_client_mentioned_no_action(db_session):
    mock_client = _mock_anthropic({})

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(select(ClientContext))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_new_client_creates_record(db_session):
    payload = {"client_name": "NovaTech", "facts": {"contact": "Marie"}}
    mock_client = _mock_anthropic(payload)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(
        select(ClientContext).where(ClientContext.client_name == "NovaTech")
    )
    ctx = result.scalar_one()
    assert ctx.tenant_id == TENANT_ID
    assert ctx.context_json == {"contact": "Marie"}


@pytest.mark.asyncio
async def test_haiku_error_no_crash(db_session):
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(side_effect=Exception("API down"))

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(select(ClientContext))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_haiku_returns_invalid_json_no_crash(db_session):
    text_block = MagicMock()
    text_block.text = "not valid json"
    resp = MagicMock()
    resp.content = [text_block]
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=resp)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(select(ClientContext))
    assert result.scalars().all() == []
