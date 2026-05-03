import json
import uuid
import zipfile
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agent.tools.export import export_data

TENANT_ID = uuid.uuid4()


def _make_memo(content: str) -> MagicMock:
    memo = MagicMock()
    memo.__table__ = MagicMock()
    col_id = MagicMock()
    col_id.name = "id"
    col_content = MagicMock()
    col_content.name = "content"
    col_tenant = MagicMock()
    col_tenant.name = "tenant_id"
    col_created = MagicMock()
    col_created.name = "created_at"
    col_embed = MagicMock()
    col_embed.name = "embedding"
    memo.__table__.columns = [col_id, col_tenant, col_content, col_embed, col_created]
    memo.id = uuid.uuid4()
    memo.tenant_id = TENANT_ID
    memo.content = content
    memo.created_at = "2025-01-01T00:00:00"
    return memo


def _make_convo(role: str, content: str) -> MagicMock:
    msg = MagicMock()
    msg.__table__ = MagicMock()
    col_id = MagicMock()
    col_id.name = "id"
    col_tenant = MagicMock()
    col_tenant.name = "tenant_id"
    col_role = MagicMock()
    col_role.name = "role"
    col_content = MagicMock()
    col_content.name = "content"
    col_created = MagicMock()
    col_created.name = "created_at"
    msg.__table__.columns = [col_id, col_tenant, col_role, col_content, col_created]
    msg.id = uuid.uuid4()
    msg.tenant_id = TENANT_ID
    msg.role = role
    msg.content = content
    msg.created_at = "2025-01-01T00:00:00"
    return msg


def _mock_session(memos, convos):
    session = AsyncMock()
    memo_result = MagicMock()
    memo_result.scalars.return_value.all.return_value = memos
    convo_result = MagicMock()
    convo_result.scalars.return_value.all.return_value = convos
    session.execute = AsyncMock(side_effect=[memo_result, convo_result])
    return session


@pytest.mark.asyncio
async def test_export_generates_zip_with_data():
    memos = [_make_memo("Budget 5000 euros")]
    convos = [_make_convo("user", "Bonjour"), _make_convo("assistant", "Salut")]
    session = _mock_session(memos, convos)

    result = await export_data(session, TENANT_ID)

    assert result["status"] == "ok"
    assert result["memos_count"] == 1
    assert result["conversations_count"] == 2


@pytest.mark.asyncio
async def test_export_sends_document_via_bot():
    memos = [_make_memo("note")]
    convos = [_make_convo("user", "hi")]
    session = _mock_session(memos, convos)
    bot = MagicMock()
    bot.send_document = AsyncMock()

    await export_data(session, TENANT_ID, bot=bot, chat_id=123)

    bot.send_document.assert_called_once()
    call_kwargs = bot.send_document.call_args.kwargs
    assert call_kwargs["chat_id"] == 123
    doc = call_kwargs["document"]
    assert doc.name == "export.zip"
    doc.seek(0)
    with zipfile.ZipFile(doc) as zf:
        assert "memos.json" in zf.namelist()
        assert "conversations.json" in zf.namelist()
        memos_data = json.loads(zf.read("memos.json"))
        assert len(memos_data) == 1
        assert memos_data[0]["content"] == "note"


@pytest.mark.asyncio
async def test_export_empty_data():
    session = _mock_session([], [])

    result = await export_data(session, TENANT_ID)

    assert result["status"] == "ok"
    assert result["memos_count"] == 0
    assert result["conversations_count"] == 0


@pytest.mark.asyncio
async def test_export_without_bot_does_not_send():
    session = _mock_session([_make_memo("x")], [])
    bot = MagicMock()
    bot.send_document = AsyncMock()

    await export_data(session, TENANT_ID, bot=None, chat_id=None)

    bot.send_document.assert_not_called()
