import json
import logging

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.client_context import ClientContext

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = (
    "Identify which client is being discussed in this exchange. "
    "Extract the client name and any business facts "
    "(payment habits, preferences, project details, relationship notes). "
    'Return JSON: {"client_name": str, "facts": {key: value}}. '
    "Return empty {} if no client is mentioned."
)


async def enrich_client_context_from_conversation(
    tenant_id: str,
    messages: list[dict],
    session: AsyncSession,
) -> None:
    last_exchange = messages[-2:] if len(messages) >= 2 else messages

    try:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        response = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=256,
            system=EXTRACTION_PROMPT,
            messages=last_exchange,
        )
        raw = response.content[0].text.strip()
    except Exception:
        logger.exception("Haiku enrichment call failed")
        return

    try:
        extracted = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Haiku returned non-JSON: %s", raw)
        return

    if not extracted or "client_name" not in extracted:
        return

    client_name: str = extracted["client_name"]
    new_facts: dict = extracted.get("facts", {})
    if not client_name:
        return

    try:
        stmt = select(ClientContext).where(
            ClientContext.tenant_id == tenant_id,
            ClientContext.client_name == client_name,
        )
        result = await session.execute(stmt)
        ctx = result.scalar_one_or_none()

        if ctx is None:
            ctx = ClientContext(
                tenant_id=tenant_id,
                client_id=client_name,
                client_name=client_name,
                context_json=new_facts,
            )
            session.add(ctx)
        else:
            merged = {**(ctx.context_json or {}), **new_facts}
            ctx.context_json = merged

        await session.commit()
    except Exception:
        logger.exception("Failed to persist client context for %s", client_name)
        await session.rollback()
