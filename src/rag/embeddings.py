"""Generate text embeddings via OpenAI text-embedding-3-small."""

import asyncio
import uuid
from functools import lru_cache

from openai import AsyncOpenAI

from src.config import settings
from src.observability.llm_usage import record_openai_embedding

_EMBEDDING_MODEL = "text-embedding-3-small"


@lru_cache(maxsize=1)
def _client() -> AsyncOpenAI:
    return AsyncOpenAI(api_key=settings.openai_api_key)


async def generate_embedding(
    text: str,
    *,
    tenant_id: uuid.UUID | None = None,
    context: str | None = None,
) -> list[float]:
    """Return the embedding vector for *text*."""
    response = await _client().embeddings.create(model=_EMBEDDING_MODEL, input=text)
    asyncio.create_task(
        record_openai_embedding(
            response, tenant_id=tenant_id, model=_EMBEDDING_MODEL, context=context
        )
    )
    return response.data[0].embedding
