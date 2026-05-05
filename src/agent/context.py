import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.conversation import ConversationMessage
from src.models.tenant_profile import TenantProfile
from src.rag.search import search_memory

logger = logging.getLogger(__name__)


async def build_context(session: AsyncSession, tenant_id: uuid.UUID) -> tuple[str, list[dict]]:
    """Return ``(extra_system, chat_messages)`` for the Anthropic API.

    ``chat_messages`` are the last 10 ConversationMessages in chronological
    order, all with role ``user`` or ``assistant`` (Anthropic does not accept
    ``system`` inside ``messages``).

    ``extra_system`` is concatenated to the agent's base system prompt by the
    caller. It carries the tenant business profile and top-5 RAG hits when the
    most recent message is from the user.
    """
    result = await session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.tenant_id == tenant_id)
        .order_by(ConversationMessage.created_at.desc())
        .limit(10)
    )
    messages = result.scalars().all()
    messages = list(reversed(messages))
    chat_messages: list[dict] = [{"role": m.role, "content": m.content} for m in messages]

    system_parts: list[str] = []

    profile_row = await session.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_id))
    profile = profile_row.scalar_one_or_none()
    if profile and profile.profile_json:
        system_parts.append(f"Profil business du tenant: {json.dumps(profile.profile_json)}")

    last_user_content: str | None = None
    for msg in reversed(chat_messages):
        if msg["role"] == "user":
            last_user_content = msg["content"]
            break

    if last_user_content:
        try:
            rag_results = await search_memory(session, tenant_id, last_user_content, limit=5)
            if rag_results:
                rag_text = "\n".join(f"- {r}" for r in rag_results)
                system_parts.append(f"Contexte mémoire pertinent:\n{rag_text}")
        except Exception:
            # search_memory failed (likely a SQL error against memory_embeddings).
            # The Postgres transaction is now aborted; rollback so the caller's
            # later session.commit() doesn't fail with "current transaction is
            # aborted, commands ignored until end of transaction block".
            logger.exception("RAG search failed while building agent context; rolling back to recover the session")
            await session.rollback()

    return "\n\n".join(system_parts), chat_messages
