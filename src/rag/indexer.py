"""Index a text chunk into the vector memory for a given tenant."""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.memory import MemoryEmbedding
from src.rag.embeddings import generate_embedding

MAX_CHUNK_SIZE = 2000

METADATA_FIELDS = frozenset(
    {
        "source_type",
        "client_name",
        "amount",
        "currency",
        "reference_date",
        "external_id",
    }
)


def _split_chunks(text: str, max_size: int = MAX_CHUNK_SIZE) -> list[str]:
    if len(text) <= max_size:
        return [text]
    chunks: list[str] = []
    while text:
        chunks.append(text[:max_size])
        text = text[max_size:]
    return chunks


async def index_text(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    text: str,
    **kwargs: Any,
) -> None:
    """Embed *text* and persist it as a MemoryEmbedding for *tenant_id*.

    Accepts optional metadata kwargs: source_type, client_name, amount,
    currency, reference_date, external_id.  Text longer than MAX_CHUNK_SIZE
    is split into chunks that each get the same metadata.
    """
    metadata = {k: v for k, v in kwargs.items() if k in METADATA_FIELDS and v is not None}
    chunks = _split_chunks(text)

    for chunk in chunks:
        embedding = await generate_embedding(chunk, tenant_id=tenant_id, context="rag_index")
        memory = MemoryEmbedding(
            tenant_id=tenant_id,
            content=chunk,
            embedding=embedding,
            **metadata,
        )
        session.add(memory)

    await session.commit()
