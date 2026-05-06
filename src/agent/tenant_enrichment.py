import json
import logging
import uuid

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent._haiku_json import parse_haiku_json
from src.config import settings
from src.models.tenant_profile import TenantProfile

logger = logging.getLogger(__name__)

ENRICHMENT_PROMPT = (
    "Extract any new business facts from this exchange. "
    "Return JSON with fields like: business_type, industry, typical_clients, "
    "services, location, team_size, preferences. "
    "Only include fields where you found NEW information not already in the current profile. "
    "Return empty {} if nothing new."
)


async def enrich_tenant_profile(
    tenant_id: uuid.UUID,
    last_exchange: list[dict],
    current_profile: dict | None,
    session: AsyncSession,
) -> None:
    try:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

        system = ENRICHMENT_PROMPT
        if current_profile:
            system += f"\n\nCurrent profile: {json.dumps(current_profile)}"

        response = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            system=system,
            messages=last_exchange,
        )

        raw = response.content[0].text if response.content else ""
        new_facts = parse_haiku_json(raw)
        if new_facts is None:
            logger.warning(
                "tenant enrichment got non-JSON Haiku response for %s: %s",
                tenant_id,
                raw[:200],
            )
            return

        if not new_facts:
            return

        merged = {**(current_profile or {}), **new_facts}

        result = await session.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_id))
        profile = result.scalar_one_or_none()

        if profile:
            profile.profile_json = merged
        else:
            session.add(TenantProfile(tenant_id=tenant_id, profile_json=merged))

        await session.commit()

    except Exception:
        logger.exception("tenant enrichment failed for %s", tenant_id)
