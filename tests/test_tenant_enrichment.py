import logging
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.tenant_enrichment import enrich_tenant_profile
from src.models.tenant_profile import TenantProfile


def _make_haiku_response(text: str) -> MagicMock:
    block = MagicMock()
    block.text = text
    response = MagicMock()
    response.content = [block]
    return response


TENANT_ID = uuid.uuid4()

EXCHANGE = [
    {"role": "user", "content": "Je suis architecte a Lyon avec 5 employes"},
    {"role": "assistant", "content": "Merci pour ces informations."},
]


@pytest.mark.asyncio
async def test_haiku_called_with_correct_prompt():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response("{}")

    session = AsyncMock()

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    call_kwargs = mock_client.messages.create.call_args.kwargs
    assert call_kwargs["model"] == "claude-haiku-4-5-20251001"
    assert "business_type" in call_kwargs["system"]

    # Conversation is passed as data inside a single user turn (not as chat
    # history) so Haiku stays in extraction mode and doesn't continue the
    # dialogue.
    messages = call_kwargs["messages"]
    assert len(messages) == 1
    assert messages[0]["role"] == "user"
    transcript = messages[0]["content"]
    assert "Je suis architecte a Lyon" in transcript
    assert "Merci pour ces informations" in transcript


@pytest.mark.asyncio
async def test_new_facts_merged_into_existing_profile():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response('{"location": "Lyon", "team_size": "5"}')

    existing_profile = TenantProfile(tenant_id=TENANT_ID, profile_json={"industry": "architecture"})

    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = existing_profile

    session = AsyncMock()
    session.execute.return_value = result_mock

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, {"industry": "architecture"}, session)

    assert existing_profile.profile_json == {
        "industry": "architecture",
        "location": "Lyon",
        "team_size": "5",
    }
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_empty_response_no_db_write():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response("{}")

    session = AsyncMock()

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_creates_new_profile_when_none_exists():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response('{"business_type": "freelance"}')

    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = None

    session = AsyncMock()
    session.execute.return_value = result_mock

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    session.add.assert_called_once()
    added = session.add.call_args[0][0]
    assert isinstance(added, TenantProfile)
    assert added.profile_json == {"business_type": "freelance"}
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_haiku_failure_no_crash():
    mock_client = AsyncMock()
    mock_client.messages.create.side_effect = RuntimeError("API down")

    session = AsyncMock()

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_malformed_json_no_crash():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response("not json at all")

    session = AsyncMock()

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_malformed_json_logs_warning_not_error(caplog):
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response(
        "Sure, here are the facts: the user is in Lyon."
    )

    session = AsyncMock()

    with caplog.at_level(logging.DEBUG, logger="src.agent.tenant_enrichment"):
        with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
            await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    enrichment_records = [r for r in caplog.records if r.name == "src.agent.tenant_enrichment"]
    assert enrichment_records, "expected at least one log record from tenant_enrichment"
    assert all(r.levelno < logging.ERROR for r in enrichment_records), (
        f"non-JSON Haiku response should not log at ERROR level; got {[r.levelname for r in enrichment_records]}"
    )
    assert any(r.levelno == logging.WARNING for r in enrichment_records), (
        "non-JSON Haiku response should log a WARNING"
    )
    assert all(r.exc_info is None for r in enrichment_records), (
        "non-JSON Haiku response should not log a traceback"
    )


@pytest.mark.asyncio
async def test_current_profile_included_in_system_prompt():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response("{}")

    session = AsyncMock()
    current = {"industry": "tech"}

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, current, session)

    system = mock_client.messages.create.call_args.kwargs["system"]
    assert '"industry": "tech"' in system


@pytest.mark.asyncio
async def test_markdown_fenced_json_parsed():
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response('```json\n{"location": "Paris"}\n```')

    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = None

    session = AsyncMock()
    session.execute.return_value = result_mock

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    added = session.add.call_args[0][0]
    assert added.profile_json == {"location": "Paris"}


@pytest.mark.asyncio
async def test_empty_haiku_content_no_crash(caplog):
    # Regression: in prod Haiku occasionally returns response.content == [],
    # which made `response.content[0].text` raise IndexError. The function
    # must treat that as "no JSON" and skip — not log a traceback.
    mock_client = AsyncMock()
    empty_response = MagicMock()
    empty_response.content = []
    mock_client.messages.create.return_value = empty_response

    session = AsyncMock()

    with caplog.at_level(logging.DEBUG, logger="src.agent.tenant_enrichment"):
        with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
            await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    session.commit.assert_not_awaited()
    enrichment_records = [r for r in caplog.records if r.name == "src.agent.tenant_enrichment"]
    assert all(r.exc_info is None for r in enrichment_records), (
        f"empty Haiku response should not log a traceback; got {[r.levelname for r in enrichment_records]}"
    )


@pytest.mark.asyncio
async def test_prose_prefixed_json_parsed():
    # Regression: Haiku sometimes prefixes the JSON with prose like
    # "Based on the conversation, here are the facts: {...}". The robust
    # extractor must still recover the JSON object.
    mock_client = AsyncMock()
    mock_client.messages.create.return_value = _make_haiku_response(
        'Here are the new facts I extracted: {"location": "Marseille", "team_size": "3"}'
    )

    result_mock = MagicMock()
    result_mock.scalar_one_or_none.return_value = None

    session = AsyncMock()
    session.execute.return_value = result_mock

    with patch("src.agent.tenant_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_tenant_profile(TENANT_ID, EXCHANGE, None, session)

    added = session.add.call_args[0][0]
    assert added.profile_json == {"location": "Marseille", "team_size": "3"}
