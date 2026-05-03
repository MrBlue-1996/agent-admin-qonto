import io
import json
import uuid
import zipfile
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.conversation import ConversationMessage
from src.models.memory import MemoryEmbedding


def _serialize_row(obj: MemoryEmbedding | ConversationMessage) -> dict:
    result = {}
    for col in obj.__table__.columns:
        val = getattr(obj, col.name)
        if isinstance(val, (uuid.UUID, datetime)):
            val = str(val)
        elif col.name == "embedding":
            continue
        result[col.name] = val
    return result


async def export_data(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    bot=None,
    chat_id: int | None = None,
) -> dict:
    memos_result = await session.execute(
        select(MemoryEmbedding).where(MemoryEmbedding.tenant_id == tenant_id)
    )
    memos = [_serialize_row(m) for m in memos_result.scalars().all()]

    convos_result = await session.execute(
        select(ConversationMessage).where(ConversationMessage.tenant_id == tenant_id)
    )
    convos = [_serialize_row(c) for c in convos_result.scalars().all()]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("memos.json", json.dumps(memos, ensure_ascii=False, indent=2))
        zf.writestr("conversations.json", json.dumps(convos, ensure_ascii=False, indent=2))
    buf.seek(0)

    if bot and chat_id:
        buf.name = "export.zip"
        await bot.send_document(chat_id=chat_id, document=buf)

    return {
        "status": "ok",
        "memos_count": len(memos),
        "conversations_count": len(convos),
    }
