import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select

from src.agent.client_enrichment import (
    ENRICHABLE_TOOLS,
    _extract_client_id,
    _extract_invoice_fact,
    _extract_quote_fact,
    _merge_list_no_dupes,
    enrich_client_context_from_conversation,
    enrich_client_context_from_tool,
)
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

    result = await db_session.execute(select(ClientContext).where(ClientContext.tenant_id == TENANT_ID))
    ctx = result.scalar_one()
    assert ctx.client_name == "Dupont Construction"
    assert ctx.context_json == {"sector": "BTP"}


@pytest.mark.asyncio
async def test_facts_merged_into_existing_context(db_session):
    existing = ClientContext(
        tenant_id=TENANT_ID,
        client_id="Dupont Construction",
        client_name="Dupont Construction",
        context_json={"sector": "BTP"},
    )
    db_session.add(existing)
    await db_session.commit()

    payload = {"client_name": "Dupont Construction", "facts": {"payment": "30 jours"}}
    mock_client = _mock_anthropic(payload)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, db_session)

    result = await db_session.execute(select(ClientContext).where(ClientContext.tenant_id == TENANT_ID))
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

    result = await db_session.execute(select(ClientContext).where(ClientContext.client_name == "NovaTech"))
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


@pytest.mark.asyncio
async def test_haiku_response_in_markdown_json_fence_is_parsed():
    # Regression: in prod Haiku frequently wraps its JSON in ```json ... ```
    # fences. Without stripping them, json.loads raises and the client facts
    # are silently dropped (logged as WARNING). Strip the fences so the
    # extraction still happens.
    text_block = MagicMock()
    text_block.text = (
        '```json\n'
        '{"client_name": "Sopharmad", "facts": {"sector": "medical equipment"}}\n'
        '```'
    )
    resp = MagicMock()
    resp.content = [text_block]
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=resp)

    session = _mock_session(existing_row=None)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, session)

    session.add.assert_called_once()
    created = session.add.call_args[0][0]
    assert created.client_name == "Sopharmad"
    assert created.context_json == {"sector": "medical equipment"}
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_haiku_prose_prefixed_json_is_parsed():
    # Regression: Haiku sometimes returns prose before the JSON, e.g.
    # "Based on the conversation, here is the data: {...}". The robust
    # parser must scan past the prose and recover the embedded object.
    text_block = MagicMock()
    text_block.text = (
        "Based on the conversation, here is the extracted data: "
        '{"client_name": "Sopharmad", "facts": {"agency": "Market Action"}}'
    )
    resp = MagicMock()
    resp.content = [text_block]
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=resp)

    session = _mock_session(existing_row=None)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, session)

    session.add.assert_called_once()
    created = session.add.call_args[0][0]
    assert created.client_name == "Sopharmad"
    assert created.context_json == {"agency": "Market Action"}
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_haiku_empty_content_no_crash():
    # Regression: Haiku may return response.content == []. The old code
    # raised IndexError on response.content[0]. The fix must treat empty
    # content as "no JSON" and return cleanly.
    resp = MagicMock()
    resp.content = []
    mock_client = AsyncMock()
    mock_client.messages.create = AsyncMock(return_value=resp)

    session = _mock_session(existing_row=None)

    with patch("src.agent.client_enrichment.anthropic.AsyncAnthropic", return_value=mock_client):
        await enrich_client_context_from_conversation(TENANT_ID, MESSAGES, session)

    session.add.assert_not_called()
    session.commit.assert_not_awaited()


# ─── Deterministic enrichment tests (issue #57) ──────────────────────────────


# ---------------------------------------------------------------------------
# _extract_client_id
# ---------------------------------------------------------------------------


class TestExtractClientId:
    def test_top_level_client_id(self):
        assert _extract_client_id({"client_id": "c-1", "id": "q-1"}) == "c-1"

    def test_nested_in_quote(self):
        assert _extract_client_id({"quote": {"client_id": "c-2", "id": "q-2"}}) == "c-2"

    def test_nested_in_invoice(self):
        assert _extract_client_id({"invoice": {"client_id": "c-3", "id": "inv-1"}}) == "c-3"

    def test_client_create_result(self):
        assert _extract_client_id({"id": "c-4", "name": "Acme"}) == "c-4"

    def test_no_client_id(self):
        assert _extract_client_id({"status": "ok"}) is None

    def test_non_dict_returns_none(self):
        assert _extract_client_id("plain string") is None


# ---------------------------------------------------------------------------
# _extract_quote_fact
# ---------------------------------------------------------------------------


class TestExtractQuoteFact:
    def test_flat_quote(self):
        result = {"id": "q-1", "number": "Q-001", "status": "draft", "issue_date": "2026-04-28"}
        fact = _extract_quote_fact(result)
        assert fact == {"id": "q-1", "number": "Q-001", "status": "draft", "issue_date": "2026-04-28"}

    def test_wrapped_quote_with_total(self):
        result = {
            "quote": {
                "id": "q-2",
                "status": "sent",
                "total_amount": {"value": "1600.00", "currency": "EUR"},
            }
        }
        fact = _extract_quote_fact(result)
        assert fact["id"] == "q-2"
        assert fact["amount"] == "1600.00"

    def test_no_id_returns_none(self):
        assert _extract_quote_fact({"status": "draft"}) is None


# ---------------------------------------------------------------------------
# _extract_invoice_fact
# ---------------------------------------------------------------------------


class TestExtractInvoiceFact:
    def test_flat_invoice(self):
        result = {"id": "inv-1", "number": "F-001", "status": "finalized", "due_date": "2026-05-28"}
        fact = _extract_invoice_fact(result)
        assert fact == {"id": "inv-1", "number": "F-001", "status": "finalized", "due_date": "2026-05-28"}

    def test_wrapped_invoice(self):
        result = {"invoice": {"id": "inv-2", "status": "draft", "total_amount": {"value": "500.00"}}}
        fact = _extract_invoice_fact(result)
        assert fact["id"] == "inv-2"
        assert fact["amount"] == "500.00"

    def test_scalar_total_amount(self):
        fact = _extract_invoice_fact({"id": "inv-3", "total_amount": 1234})
        assert fact["amount"] == "1234"


# ---------------------------------------------------------------------------
# _merge_list_no_dupes
# ---------------------------------------------------------------------------


class TestMergeListNoDupes:
    def test_adds_new_item(self):
        existing = [{"id": "a", "status": "draft"}]
        result = _merge_list_no_dupes(existing, {"id": "b", "status": "sent"})
        assert len(result) == 2

    def test_replaces_existing_by_id(self):
        existing = [{"id": "a", "status": "draft"}, {"id": "b", "status": "draft"}]
        result = _merge_list_no_dupes(existing, {"id": "a", "status": "sent"})
        assert len(result) == 2
        updated = next(item for item in result if item["id"] == "a")
        assert updated["status"] == "sent"

    def test_no_id_appends(self):
        existing = [{"foo": 1}]
        result = _merge_list_no_dupes(existing, {"foo": 2})
        assert len(result) == 2


# ---------------------------------------------------------------------------
# enrich_client_context_from_tool — integration with mock DB
# ---------------------------------------------------------------------------


def _mock_session(existing_row=None):
    session = AsyncMock()
    session.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = existing_row
    session.execute.return_value = mock_result
    return session


def _make_row(context_json=None, client_name=None):
    row = MagicMock()
    row.context_json = context_json if context_json is not None else {}
    row.client_name = client_name
    return row


@pytest.mark.asyncio
async def test_quote_tool_creates_new_context():
    session = _mock_session(existing_row=None)

    tool_result = {
        "quote": {
            "id": "q-100",
            "client_id": "c-1",
            "number": "Q-042",
            "status": "draft",
            "total_amount": {"value": "800.00", "currency": "EUR"},
        }
    }

    await enrich_client_context_from_tool("tenant-1", "qonto_create_quote", tool_result, session)

    session.add.assert_called_once()
    session.commit.assert_awaited_once()

    created = session.add.call_args[0][0]
    assert created.context_json["quotes"][0]["id"] == "q-100"
    assert created.context_json["quotes"][0]["amount"] == "800.00"


@pytest.mark.asyncio
async def test_invoice_tool_updates_existing_context():
    existing = _make_row(context_json={"quotes": [{"id": "q-1", "status": "draft"}]})
    session = _mock_session(existing_row=existing)

    tool_result = {"id": "inv-1", "client_id": "c-1", "status": "finalized", "number": "F-001"}

    await enrich_client_context_from_tool("tenant-1", "qonto_finalize_invoice", tool_result, session)

    assert "invoices" in existing.context_json
    assert existing.context_json["invoices"][0]["id"] == "inv-1"
    assert existing.context_json["quotes"] == [{"id": "q-1", "status": "draft"}]
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_client_create_stores_client_info():
    session = _mock_session(existing_row=None)

    tool_result = {"id": "c-5", "name": "Acme Corp", "email": "acme@example.com", "vat_number": "FR12345"}

    await enrich_client_context_from_tool("tenant-1", "qonto_client_create", tool_result, session)

    created = session.add.call_args[0][0]
    assert created.client_name == "Acme Corp"
    assert created.context_json["client_info"]["name"] == "Acme Corp"
    assert created.context_json["client_info"]["email"] == "acme@example.com"


@pytest.mark.asyncio
async def test_no_client_id_does_nothing():
    session = _mock_session()

    await enrich_client_context_from_tool("tenant-1", "qonto_create_quote", {"status": "ok"}, session)

    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_error_result_does_nothing():
    session = _mock_session()

    await enrich_client_context_from_tool("tenant-1", "qonto_create_quote", {"error": "fail"}, session)

    session.execute.assert_not_awaited()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_merge_replaces_existing_quote():
    existing = _make_row(
        context_json={
            "quotes": [{"id": "q-1", "status": "draft", "number": "Q-001"}],
        }
    )
    session = _mock_session(existing_row=existing)

    tool_result = {"quote": {"id": "q-1", "client_id": "c-1", "status": "sent", "number": "Q-001"}}

    await enrich_client_context_from_tool("tenant-1", "qonto_send_quote", tool_result, session)

    quotes = existing.context_json["quotes"]
    assert len(quotes) == 1
    assert quotes[0]["status"] == "sent"


@pytest.mark.asyncio
async def test_upsert_existing_record_no_duplicate_row():
    existing = _make_row(context_json={"quotes": [{"id": "q-old", "status": "draft"}]})
    session = _mock_session(existing_row=existing)

    tool_result = {"quote": {"id": "q-new", "client_id": "c-1", "status": "draft"}}

    await enrich_client_context_from_tool("tenant-1", "qonto_create_quote", tool_result, session)

    session.add.assert_not_called()
    assert len(existing.context_json["quotes"]) == 2
    session.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# ENRICHABLE_TOOLS constant
# ---------------------------------------------------------------------------


class TestEnrichableTools:
    def test_contains_quote_tools(self):
        assert "qonto_create_quote" in ENRICHABLE_TOOLS
        assert "qonto_update_quote" in ENRICHABLE_TOOLS
        assert "qonto_send_quote" in ENRICHABLE_TOOLS
        assert "qonto_validate_quote" in ENRICHABLE_TOOLS

    def test_contains_invoice_tools(self):
        assert "qonto_create_invoice" in ENRICHABLE_TOOLS
        assert "qonto_update_invoice" in ENRICHABLE_TOOLS
        assert "qonto_finalize_invoice" in ENRICHABLE_TOOLS
        assert "qonto_send_invoice" in ENRICHABLE_TOOLS

    def test_contains_client_tools(self):
        assert "qonto_client_create" in ENRICHABLE_TOOLS

    def test_excludes_read_tools(self):
        assert "qonto_list_quotes" not in ENRICHABLE_TOOLS
        assert "qonto_get_invoice" not in ENRICHABLE_TOOLS
        assert "qonto_client_find" not in ENRICHABLE_TOOLS
