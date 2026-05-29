import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.context import build_context
from src.agent.loop import (
    _WRITE_TOOLS,
    SYSTEM_PROMPT,
    TOOLS,
    _build_system_blocks,
    _extract_ref,
    run_agent,
)
from src.models.conversation import ConversationMessage
from src.models.tenant_profile import TenantProfile

# ── context tests (pre-existing) ────────────────────────────────────


@pytest.mark.asyncio
async def test_build_context_returns_last_40(db_session):
    tenant_id = uuid.uuid4()

    for i in range(50):
        db_session.add(
            ConversationMessage(
                tenant_id=tenant_id,
                role="user" if i % 2 == 0 else "assistant",
                content=f"message {i}",
            )
        )
    await db_session.commit()

    profile_text, dynamic_text, chat = await build_context(db_session, tenant_id)

    assert profile_text is None
    assert dynamic_text == ""
    assert len(chat) == 40
    assert chat[0]["content"] == "message 10"
    assert chat[-1]["content"] == "message 49"
    for entry in chat:
        assert entry["role"] in ("user", "assistant")
        assert "content" in entry


@pytest.mark.asyncio
async def test_build_context_empty_tenant(db_session):
    tenant_id = uuid.uuid4()

    profile_text, dynamic_text, chat = await build_context(db_session, tenant_id)

    assert profile_text is None
    assert dynamic_text == ""
    assert chat == []


@pytest.mark.asyncio
async def test_build_context_injects_profile(db_session):
    tenant_id = uuid.uuid4()
    profile_data = {"sector": "SaaS", "employees": 12}

    db_session.add(TenantProfile(tenant_id=tenant_id, profile_json=profile_data))
    db_session.add(ConversationMessage(tenant_id=tenant_id, role="user", content="hello"))
    await db_session.commit()

    profile_text, _dynamic, chat = await build_context(db_session, tenant_id)

    assert profile_text is not None
    assert "Profil business" in profile_text
    assert json.dumps(profile_data) in profile_text
    assert chat[-1]["content"] == "hello"
    for entry in chat:
        assert entry["role"] in ("user", "assistant")


@pytest.mark.asyncio
async def test_build_context_no_profile(db_session):
    tenant_id = uuid.uuid4()

    db_session.add(ConversationMessage(tenant_id=tenant_id, role="user", content="hello"))
    await db_session.commit()

    profile_text, _dynamic, chat = await build_context(db_session, tenant_id)

    assert profile_text is None
    assert chat[-1]["content"] == "hello"


@pytest.mark.asyncio
async def test_build_context_profile_without_json(db_session):
    tenant_id = uuid.uuid4()

    db_session.add(TenantProfile(tenant_id=tenant_id, profile_json=None))
    db_session.add(ConversationMessage(tenant_id=tenant_id, role="user", content="hello"))
    await db_session.commit()

    profile_text, _dynamic, _chat = await build_context(db_session, tenant_id)

    assert profile_text is None


def test_recent_refs_block_parses_and_dedupes():
    from datetime import datetime

    from src.agent.context import _recent_refs_block

    msgs = [
        SimpleNamespace(
            role="user",
            content="crée un devis",
            created_at=datetime(2026, 5, 5, 10, 49),
        ),
        SimpleNamespace(
            role="assistant",
            content="OK [ref:qonto_create_quote id=abc-123, number=D-2026-014]",
            created_at=datetime(2026, 5, 5, 10, 50),
        ),
        SimpleNamespace(
            role="user",
            content="oui",
            created_at=datetime(2026, 5, 5, 10, 51),
        ),
        SimpleNamespace(
            role="assistant",
            content="Doublon créé [ref:qonto_create_quote id=def-456, number=D-2024-001]",
            created_at=datetime(2026, 5, 5, 10, 52),
        ),
    ]

    block = _recent_refs_block(msgs)
    assert "Objets récemment créés" in block
    assert "abc-123" in block
    assert "def-456" in block
    assert "D-2026-014" in block
    assert "D-2024-001" in block
    # most recent first
    assert block.index("def-456") < block.index("abc-123")


def test_recent_refs_block_empty_when_no_refs():
    from src.agent.context import _recent_refs_block

    msgs = [
        SimpleNamespace(role="assistant", content="Hello", created_at=None),
        SimpleNamespace(role="user", content="hi", created_at=None),
    ]
    assert _recent_refs_block(msgs) == ""


def test_recent_refs_block_parses_ref_with_url_field():
    # The new ref format includes an optional url= field. Regex must still
    # match and extract id/number correctly without the URL leaking into the
    # number capture.
    from datetime import datetime

    from src.agent.context import _recent_refs_block

    msgs = [
        SimpleNamespace(
            role="assistant",
            content="OK [ref:qonto_create_quote id=q-9, number=D-2026-099, url=https://q.qonto.com/q-9]",
            created_at=datetime(2026, 5, 5, 10, 50),
        ),
    ]

    block = _recent_refs_block(msgs)
    assert "q-9" in block
    assert "D-2026-099" in block
    # The URL itself is not displayed in the system-prompt block (only id+number).
    assert "https://" not in block


def _mock_session():
    """Lightweight mock session for run_agent tests that avoids needing a real DB."""
    s = MagicMock()
    s.add = MagicMock()
    s.commit = AsyncMock()
    empty_result = MagicMock()
    empty_result.scalar_one_or_none = MagicMock(return_value=None)
    s.execute = AsyncMock(return_value=empty_result)
    return s


# ── system prompt rules ──────────────────────────────────────────────


def test_system_prompt_contains_rule_5():
    assert "qonto_client_find" in SYSTEM_PROMPT
    assert "qonto_list_quotes" in SYSTEM_PROMPT
    assert "qonto_list_invoices" in SYSTEM_PROMPT
    assert "résous d'abord l'ID" in SYSTEM_PROMPT


def test_system_prompt_contains_rule_6():
    assert "ne crée PAS un nouveau doublon" in SYSTEM_PROMPT


def test_system_prompt_has_six_rules():
    lines = [
        line for line in SYSTEM_PROMPT.splitlines() if line.strip().startswith(("1.", "2.", "3.", "4.", "5.", "6."))
    ]
    assert len(lines) == 6


# ── _build_system_blocks ─────────────────────────────────────────────


def test_build_system_blocks_caches_base_prompt_only_when_no_profile():
    blocks = _build_system_blocks(None, "")
    assert len(blocks) == 1
    assert blocks[0]["text"].startswith(SYSTEM_PROMPT)
    assert blocks[0]["cache_control"] == {"type": "ephemeral"}


def test_build_system_blocks_caches_profile_as_second_breakpoint():
    blocks = _build_system_blocks("Profil business: {...}", "")
    assert len(blocks) == 2
    assert blocks[0]["text"].startswith(SYSTEM_PROMPT)
    assert blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert blocks[1]["text"] == "Profil business: {...}"
    assert blocks[1]["cache_control"] == {"type": "ephemeral"}


def test_build_system_blocks_appends_dynamic_uncached():
    blocks = _build_system_blocks("Profil business: x", "refs and rag here")
    assert len(blocks) == 3
    assert blocks[2]["text"] == "refs and rag here"
    assert "cache_control" not in blocks[2]


def test_build_system_blocks_skips_empty_dynamic():
    blocks = _build_system_blocks(None, "")
    assert len(blocks) == 1


# ── TOOLS / _WRITE_TOOLS consistency ─────────────────────────────────


def test_tools_list_not_empty():
    assert len(TOOLS) > 0


def test_write_tools_subset_of_tools():
    tool_names = {t["name"] for t in TOOLS}
    assert _WRITE_TOOLS <= tool_names


# ── _extract_ref ─────────────────────────────────────────────────────


def test_extract_ref_with_quote():
    result = {"quote": {"id": "q-123", "number": "DEV-2025-042"}}
    ref = _extract_ref("qonto_create_quote", result)
    assert ref == "[ref:qonto_create_quote id=q-123, number=DEV-2025-042]"


def test_extract_ref_with_invoice():
    result = {"client_invoice": {"id": "inv-1", "number": "FA-001"}}
    ref = _extract_ref("qonto_create_invoice", result)
    assert ref == "[ref:qonto_create_invoice id=inv-1, number=FA-001]"


def test_extract_ref_with_client():
    result = {"client": {"id": "c-99", "reference": "CLT-007"}}
    ref = _extract_ref("qonto_client_create", result)
    assert ref == "[ref:qonto_client_create id=c-99, number=CLT-007]"


def test_extract_ref_id_only():
    result = {"quote": {"id": "q-456"}}
    ref = _extract_ref("qonto_create_quote", result)
    assert ref == "[ref:qonto_create_quote id=q-456]"


def test_extract_ref_no_id():
    result = {"quote": {"status": "draft"}}
    ref = _extract_ref("qonto_create_quote", result)
    assert ref is None


def test_extract_ref_non_dict():
    assert _extract_ref("save_memo", "ok") is None
    assert _extract_ref("save_memo", ["ok"]) is None


def test_extract_ref_flat_dict():
    result = {"id": "flat-1", "number": "NUM-1"}
    ref = _extract_ref("qonto_product_create", result)
    assert ref == "[ref:qonto_product_create id=flat-1, number=NUM-1]"


def test_extract_ref_quote_includes_quote_url():
    result = {
        "quote": {
            "id": "q-1",
            "number": "D-2026-015",
            "quote_url": "https://q.qonto.com/q-1",
            "pdf_url": "https://pdf.qonto.com/q-1",
        }
    }
    ref = _extract_ref("qonto_create_quote", result)
    # quote_url is preferred over pdf_url for quotes.
    assert ref == "[ref:qonto_create_quote id=q-1, number=D-2026-015, url=https://q.qonto.com/q-1]"


def test_extract_ref_quote_falls_back_to_pdf_url():
    result = {"quote": {"id": "q-1", "number": "D-1", "pdf_url": "https://pdf.qonto.com/q-1"}}
    ref = _extract_ref("qonto_create_quote", result)
    assert ref == "[ref:qonto_create_quote id=q-1, number=D-1, url=https://pdf.qonto.com/q-1]"


def test_extract_ref_invoice_uses_invoice_url():
    result = {
        "client_invoice": {
            "id": "inv-1",
            "number": "FA-001",
            "invoice_url": "https://q.qonto.com/inv-1",
            "pdf_url": "https://pdf.qonto.com/inv-1",
        }
    }
    ref = _extract_ref("qonto_create_invoice", result)
    assert ref == "[ref:qonto_create_invoice id=inv-1, number=FA-001, url=https://q.qonto.com/inv-1]"


def test_extract_ref_invoice_falls_back_to_pdf_url():
    result = {"client_invoice": {"id": "inv-1", "number": "FA-001", "pdf_url": "https://pdf.qonto.com/inv-1"}}
    ref = _extract_ref("qonto_finalize_invoice", result)
    assert ref == "[ref:qonto_finalize_invoice id=inv-1, number=FA-001, url=https://pdf.qonto.com/inv-1]"


def test_extract_ref_client_ignores_url_fields():
    # Client/product tools never produce a url field even if the API echoes back
    # something url-shaped.
    result = {"client": {"id": "c-99", "reference": "CLT-007", "pdf_url": "https://anything"}}
    ref = _extract_ref("qonto_client_create", result)
    assert ref == "[ref:qonto_client_create id=c-99, number=CLT-007]"


def test_extract_ref_send_quote_includes_url():
    result = {"quote": {"id": "q-1", "number": "D-1", "quote_url": "https://q.qonto.com/q-1"}}
    ref = _extract_ref("qonto_send_quote", result)
    assert ref == "[ref:qonto_send_quote id=q-1, number=D-1, url=https://q.qonto.com/q-1]"


def test_extract_ref_validate_quote_picks_quote_url_first():
    # qonto_validate_quote returns both a quote and a client_invoice; the
    # outer loop in _extract_ref picks the first match (quote), so we get the
    # quote URL — consistent with the "Voir le devis" CTA label.
    result = {
        "quote": {"id": "q-1", "number": "D-1", "quote_url": "https://q.qonto.com/q-1"},
        "client_invoice": {"id": "inv-1", "number": "FA-001", "invoice_url": "https://q.qonto.com/inv-1"},
    }
    ref = _extract_ref("qonto_validate_quote", result)
    assert ref == "[ref:qonto_validate_quote id=q-1, number=D-1, url=https://q.qonto.com/q-1]"


# ── run_agent integration (mocked Anthropic) ─────────────────────────


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _tool_use_block(tool_id: str, name: str, input_data: dict):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=input_data)


def _make_response(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason)


@pytest.mark.asyncio
async def test_run_agent_no_tools():
    tenant_id = uuid.uuid4()
    session = _mock_session()
    resp = _make_response([_text_block("Bonjour !")], stop_reason="end_turn")
    mock_create = AsyncMock(return_value=resp)

    with (
        patch("src.agent.loop.anthropic.AsyncAnthropic") as mock_cls,
        patch("src.agent.loop.build_context", new_callable=AsyncMock, return_value=(None, "", [])),
    ):
        mock_cls.return_value.messages.create = mock_create
        result = await run_agent(session, tenant_id, "salut")

    assert result == "Bonjour !"
    mock_create.assert_called_once()
    system_arg = mock_create.call_args.kwargs["system"]
    assert isinstance(system_arg, list)
    assert system_arg[0]["text"].startswith(SYSTEM_PROMPT)
    assert system_arg[0]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.asyncio
async def test_run_agent_tool_loop_with_ref():
    """Agent calls a write tool, ref is appended to final text."""
    tenant_id = uuid.uuid4()
    session = _mock_session()

    tool_response = _make_response(
        [_tool_use_block("tu-1", "qonto_create_quote", {"quote_data": {}})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_text_block("Devis créé.")], stop_reason="end_turn")

    mock_create = AsyncMock(side_effect=[tool_response, final_response])
    mock_dispatch = AsyncMock(return_value={"quote": {"id": "q-99", "number": "DEV-099"}})

    with (
        patch("src.agent.loop.anthropic.AsyncAnthropic") as mock_cls,
        patch("src.agent.loop.build_context", new_callable=AsyncMock, return_value=(None, "", [])),
        patch.dict("src.agent.loop._TOOL_DISPATCH", {"qonto_create_quote": lambda t, s, i: mock_dispatch()}),
    ):
        mock_cls.return_value.messages.create = mock_create
        result = await run_agent(session, tenant_id, "crée un devis")

    assert "Devis créé." in result
    assert "[ref:qonto_create_quote id=q-99, number=DEV-099]" in result
    assert mock_create.call_count == 2


@pytest.mark.asyncio
async def test_run_agent_read_tool_no_ref():
    """Read-only tools should not append refs."""
    tenant_id = uuid.uuid4()
    session = _mock_session()

    tool_response = _make_response(
        [_tool_use_block("tu-2", "qonto_list_quotes", {})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_text_block("Voici vos devis.")], stop_reason="end_turn")

    mock_create = AsyncMock(side_effect=[tool_response, final_response])
    mock_dispatch = AsyncMock(return_value={"quotes": []})

    with (
        patch("src.agent.loop.anthropic.AsyncAnthropic") as mock_cls,
        patch("src.agent.loop.build_context", new_callable=AsyncMock, return_value=(None, "", [])),
        patch.dict("src.agent.loop._TOOL_DISPATCH", {"qonto_list_quotes": lambda t, s, i: mock_dispatch()}),
    ):
        mock_cls.return_value.messages.create = mock_create
        result = await run_agent(session, tenant_id, "liste mes devis")

    assert result == "Voici vos devis."
    assert "[ref:" not in result


@pytest.mark.asyncio
async def test_run_agent_persists_only_text_messages_no_tool_blocks():
    """ConversationMessage.content must be a plain string (final user msg + final
    assistant text). Intermediate tool_use / tool_result blocks live only in the
    in-flight `messages` list and are dropped between turns. This keeps the
    history compact when the agent rebuilds context on the next message.
    """
    tenant_id = uuid.uuid4()
    session = _mock_session()

    tool_response = _make_response(
        [_tool_use_block("tu-x", "qonto_list_quotes", {})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_text_block("Voici vos devis.")], stop_reason="end_turn")

    mock_create = AsyncMock(side_effect=[tool_response, final_response])
    # Return a large payload that would be expensive to persist verbatim.
    big_payload = {"quotes": [{"id": f"q-{i}"} for i in range(50)]}
    mock_dispatch = AsyncMock(return_value=big_payload)

    with (
        patch("src.agent.loop.anthropic.AsyncAnthropic") as mock_cls,
        patch("src.agent.loop.build_context", new_callable=AsyncMock, return_value=(None, "", [])),
        patch.dict("src.agent.loop._TOOL_DISPATCH", {"qonto_list_quotes": lambda t, s, i: mock_dispatch()}),
    ):
        mock_cls.return_value.messages.create = mock_create
        await run_agent(session, tenant_id, "liste mes devis")

    persisted_contents = [call.args[0].content for call in session.add.call_args_list]
    for content in persisted_contents:
        assert isinstance(content, str), f"Expected str, got {type(content)}: {content!r}"
        assert "q-0" not in content, "Tool-result payload leaked into ConversationMessage.content"


@pytest.mark.asyncio
async def test_run_agent_unknown_tool():
    """Unknown tool names produce an error result without crashing."""
    tenant_id = uuid.uuid4()
    session = _mock_session()

    tool_response = _make_response(
        [_tool_use_block("tu-3", "nonexistent_tool", {})],
        stop_reason="tool_use",
    )
    final_response = _make_response([_text_block("Désolé.")], stop_reason="end_turn")

    mock_create = AsyncMock(side_effect=[tool_response, final_response])

    with (
        patch("src.agent.loop.anthropic.AsyncAnthropic") as mock_cls,
        patch("src.agent.loop.build_context", new_callable=AsyncMock, return_value=(None, "", [])),
    ):
        mock_cls.return_value.messages.create = mock_create
        result = await run_agent(session, tenant_id, "fais un truc")

    assert result == "Désolé."
