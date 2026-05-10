import asyncio
import json
import logging
import uuid

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent._haiku_json import format_conversation_for_extraction, parse_haiku_json
from src.config import settings
from src.models.tenant_profile import TenantProfile
from src.observability.llm_usage import record_anthropic

logger = logging.getLogger(__name__)

ENRICHMENT_PROMPT = (
    "Tu es un EXTRACTEUR de facts business. Tu reçois un échange entre un user "
    "et son assistant. Ton seul travail est d'extraire les nouvelles infos "
    "factuelles à propos du business du user (champs possibles: business_type, "
    "industry, typical_clients, services, location, team_size, preferences). "
    "Tu n'es PAS l'assistant. Tu ne réponds PAS au user. Tu ne poses AUCUNE question. "
    "Tu ne fais aucun commentaire. Tu n'écris pas de prose.\n\n"
    "Réponds UNIQUEMENT avec un objet JSON brut, sans markdown, sans fence ```, "
    "sans texte avant ni après. Si rien de nouveau n'est extractible, réponds {}."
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
            profile_json = json.dumps(current_profile, ensure_ascii=False)
            system += f"\n\nProfil actuel (n'extraire que ce qui est nouveau): {profile_json}"

        transcript = format_conversation_for_extraction(last_exchange)
        model = "claude-haiku-4-5-20251001"
        response = await client.messages.create(
            model=model,
            max_tokens=512,
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": f"Échange à analyser:\n\n{transcript}\n\nExtrais le JSON.",
                }
            ],
        )
        asyncio.create_task(
            record_anthropic(
                response, tenant_id=tenant_id, model=model, context="tenant_enrichment"
            )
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
