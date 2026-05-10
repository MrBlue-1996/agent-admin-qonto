"""Enregistrement append-only de chaque appel LLM dans `llm_usage_logs`.

Tous les helpers ici sont **fire-and-forget safe** : ils ouvrent leur propre
session DB, swallow les exceptions, et loguent. Un échec d'enregistrement ne
doit jamais faire planter le chemin métier qui a fait l'appel LLM.

Les call sites les utilisent typiquement avec `asyncio.create_task(...)` pour
ne pas attendre l'INSERT avant de retourner la réponse au user.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Any

from src.db import async_session_factory
from src.models.llm_usage import LLMUsageLog
from src.observability.pricing import (
    cost_anthropic_usd,
    cost_openai_text_usd,
    cost_whisper_usd,
)

logger = logging.getLogger(__name__)


async def _insert(row: LLMUsageLog) -> None:
    try:
        async with async_session_factory() as session:
            session.add(row)
            await session.commit()
    except Exception:
        logger.exception("llm_usage: failed to insert row")


def _coerce_tenant(tenant_id: uuid.UUID | str | None) -> uuid.UUID | None:
    if tenant_id is None:
        return None
    if isinstance(tenant_id, uuid.UUID):
        return tenant_id
    try:
        return uuid.UUID(str(tenant_id))
    except (ValueError, TypeError):
        logger.warning("llm_usage: invalid tenant_id %r — storing as NULL", tenant_id)
        return None


async def record_anthropic(
    response: Any,
    *,
    tenant_id: uuid.UUID | str | None,
    model: str,
    context: str | None = None,
) -> None:
    """Enregistre un appel Anthropic (Messages API) à partir de la `response`."""
    try:
        usage = getattr(response, "usage", None)
        if usage is None:
            logger.warning("llm_usage(anthropic): response has no usage")
            return
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        cache_creation = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
        cache_read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)

        cost = cost_anthropic_usd(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_creation_input_tokens=cache_creation,
            cache_read_input_tokens=cache_read,
        )

        row = LLMUsageLog(
            tenant_id=_coerce_tenant(tenant_id),
            provider="anthropic",
            model=model,
            operation="completion",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_creation_input_tokens=cache_creation,
            cache_read_input_tokens=cache_read,
            cost_usd=cost,
            context=context,
        )
    except Exception:
        logger.exception("llm_usage(anthropic): failed to build row")
        return

    await _insert(row)


async def record_openai_chat(
    response: Any,
    *,
    tenant_id: uuid.UUID | str | None,
    model: str,
    context: str | None = None,
) -> None:
    try:
        usage = getattr(response, "usage", None)
        input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        output_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0

        cost = cost_openai_text_usd(model, input_tokens=input_tokens, output_tokens=output_tokens)
        row = LLMUsageLog(
            tenant_id=_coerce_tenant(tenant_id),
            provider="openai",
            model=model,
            operation="completion",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            context=context,
        )
    except Exception:
        logger.exception("llm_usage(openai_chat): failed to build row")
        return

    await _insert(row)


async def record_openai_embedding(
    response: Any,
    *,
    tenant_id: uuid.UUID | str | None,
    model: str,
    context: str | None = None,
) -> None:
    try:
        usage = getattr(response, "usage", None)
        # OpenAI embeddings expose total_tokens (no completion side).
        input_tokens = int(getattr(usage, "total_tokens", 0) or 0) if usage else 0

        cost = cost_openai_text_usd(model, input_tokens=input_tokens)
        row = LLMUsageLog(
            tenant_id=_coerce_tenant(tenant_id),
            provider="openai",
            model=model,
            operation="embedding",
            input_tokens=input_tokens,
            cost_usd=cost,
            context=context,
        )
    except Exception:
        logger.exception("llm_usage(openai_embedding): failed to build row")
        return

    await _insert(row)


async def record_openai_transcription(
    audio_seconds: float | Decimal,
    *,
    tenant_id: uuid.UUID | str | None,
    model: str = "whisper-1",
    context: str | None = None,
) -> None:
    try:
        seconds = Decimal(str(audio_seconds))
        cost = cost_whisper_usd(seconds)
        row = LLMUsageLog(
            tenant_id=_coerce_tenant(tenant_id),
            provider="openai",
            model=model,
            operation="transcription",
            audio_seconds=seconds,
            cost_usd=cost,
            context=context,
        )
    except Exception:
        logger.exception("llm_usage(transcription): failed to build row")
        return

    await _insert(row)
