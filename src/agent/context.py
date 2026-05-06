import json
import logging
import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.conversation import ConversationMessage
from src.models.tenant_profile import TenantProfile
from src.rag.search import search_memory

logger = logging.getLogger(__name__)

_HISTORY_LIMIT = 40
_RECENT_REFS_LIMIT = 5

_REF_PATTERN = re.compile(
    r"\[ref:(?P<tool>qonto_\w+)\s+id=(?P<id>[\w-]+)"
    r"(?:,\s+number=(?P<number>[^,\]]+))?"
    r"(?:,\s+url=(?P<url>[^\]]+))?"
    r"\]"
)


def _recent_refs_block(messages: list[ConversationMessage]) -> str:
    """Parse `[ref:...]` tags from recent assistant messages and format the most
    recent unique entries as a block. The model uses this block to identify
    objects already created in this conversation, so it acts on existing items
    rather than creating duplicates on user confirmation.
    """
    seen: dict[str, dict] = {}
    for msg in messages:
        if msg.role != "assistant" or not msg.content:
            continue
        for match in _REF_PATTERN.finditer(msg.content):
            tool = match.group("tool")
            rid = match.group("id")
            number = match.group("number")
            key = f"{tool}:{rid}"
            seen[key] = {
                "tool": tool,
                "id": rid,
                "number": number.strip() if number else None,
                "created_at": msg.created_at,
            }

    if not seen:
        return ""

    recent = sorted(
        seen.values(),
        key=lambda r: r["created_at"] if r["created_at"] is not None else 0,
        reverse=True,
    )[:_RECENT_REFS_LIMIT]

    lines = ["Objets récemment créés/modifiés dans cette conversation:"]
    for r in recent:
        ts = r["created_at"].strftime("%Y-%m-%d %H:%M") if r["created_at"] else ""
        suffix = f", number={r['number']}" if r["number"] else ""
        ts_part = f" ({ts})" if ts else ""
        lines.append(f"- {r['tool']}: id={r['id']}{suffix}{ts_part}")
    lines.append(
        "Si l'utilisateur confirme une action sur un objet de ce type, agis sur l'objet existant — "
        "ne le re-crée pas."
    )
    return "\n".join(lines)


async def build_context(session: AsyncSession, tenant_id: uuid.UUID) -> tuple[str, list[dict]]:
    """Return ``(extra_system, chat_messages)`` for the Anthropic API.

    ``chat_messages`` are the last 40 ConversationMessages in chronological
    order, all with role ``user`` or ``assistant``.

    ``extra_system`` is concatenated to the agent's base system prompt by the
    caller. It carries (in order): a "recent refs" block (objects created in
    this conversation), the tenant business profile, and top-5 RAG hits when
    the most recent message is from the user.
    """
    result = await session.execute(
        select(ConversationMessage)
        .where(ConversationMessage.tenant_id == tenant_id)
        .order_by(ConversationMessage.created_at.desc())
        .limit(_HISTORY_LIMIT)
    )
    messages = result.scalars().all()
    messages = list(reversed(messages))
    chat_messages: list[dict] = [{"role": m.role, "content": m.content} for m in messages]

    system_parts: list[str] = []

    refs_block = _recent_refs_block(messages)
    if refs_block:
        system_parts.append(refs_block)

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
