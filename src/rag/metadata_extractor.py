"""LLM metadata extractor — fused summary + entity extraction in a single Haiku call."""

import asyncio
import json
import logging
import uuid

import anthropic

from src.config import settings
from src.observability.llm_usage import record_anthropic

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """\
Analyze this text and return a JSON object with:
- "summary": a concise 1-2 sentence summary in French
- "client_name": the client/company name mentioned (null if none)
- "amount": the monetary amount as a number (null if none)
- "currency": the currency code like "EUR", "USD" (null if none)
- "reference_date": the date in YYYY-MM-DD format (null if none)

Text: {text}

Return ONLY valid JSON, no other text."""

EXPECTED_KEYS = {"summary", "client_name", "amount", "currency", "reference_date"}


def _fallback(text: str) -> dict:
    return {
        "summary": text[:200],
        "client_name": None,
        "amount": None,
        "currency": None,
        "reference_date": None,
    }


async def extract_metadata_with_summary(
    text: str,
    *,
    tenant_id: uuid.UUID | None = None,
) -> dict:
    """Call Haiku once to produce both a French summary and structured metadata.

    Used as fallback when regex extraction found nothing but should_index() is True.
    """
    try:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        model = "claude-haiku-4-5-20251001"
        response = await client.messages.create(
            model=model,
            max_tokens=300,
            messages=[{"role": "user", "content": EXTRACTION_PROMPT.format(text=text)}],
        )
        asyncio.create_task(
            record_anthropic(
                response, tenant_id=tenant_id, model=model, context="metadata_extractor"
            )
        )
        raw = response.content[0].text
        data = json.loads(raw)
    except (json.JSONDecodeError, IndexError, KeyError) as exc:
        logger.warning("metadata extraction: bad JSON (%s)", exc)
        return _fallback(text)
    except Exception as exc:
        logger.warning("metadata extraction: API error (%s)", exc)
        return _fallback(text)

    result: dict = {}
    for key in EXPECTED_KEYS:
        result[key] = data.get(key)

    if not result.get("summary"):
        result["summary"] = text[:200]

    return result
