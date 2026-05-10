"""Hybrid RRF search — combines semantic (pgvector) and keyword (tsvector) retrieval."""

import json
import logging
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.rag.embeddings import generate_embedding

logger = logging.getLogger(__name__)

RRF_K = 60


async def search_memory(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    query: str,
    limit: int = 5,
    *,
    client_name: str | None = None,
    amount_min: Decimal | None = None,
    amount_max: Decimal | None = None,
    reference_date_from: date | None = None,
    reference_date_to: date | None = None,
) -> list[str]:
    """Return the *limit* most relevant memory contents using hybrid RRF ranking."""
    query_embedding = await generate_embedding(query, tenant_id=tenant_id, context="rag_search")
    embedding_literal = "[" + ",".join(str(v) for v in query_embedding) + "]"

    filters = ""
    params: dict = {
        "tenant_id": str(tenant_id),
        "query": query,
        "embedding": embedding_literal,
        "limit": limit,
    }

    if client_name is not None:
        filters += " AND client_name = :client_name"
        params["client_name"] = client_name
    if amount_min is not None:
        filters += " AND amount >= :amount_min"
        params["amount_min"] = float(amount_min)
    if amount_max is not None:
        filters += " AND amount <= :amount_max"
        params["amount_max"] = float(amount_max)
    if reference_date_from is not None:
        filters += " AND reference_date >= :reference_date_from"
        params["reference_date_from"] = reference_date_from.isoformat()
    if reference_date_to is not None:
        filters += " AND reference_date <= :reference_date_to"
        params["reference_date_to"] = reference_date_to.isoformat()

    # NOTE: PG cast syntax `:name::TYPE` collides with SQLAlchemy's bind-param
    # regex (which intentionally skips `:name` followed by `::`). Always wrap
    # casts on bindparams with `CAST(:name AS TYPE)` to keep the bindparam alive.
    sql = text(f"""
        WITH semantic AS (
            SELECT id, content,
                   1 - (embedding <=> CAST(:embedding AS vector)) AS score,
                   ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:embedding AS vector)) AS rank
            FROM memory_embeddings
            WHERE tenant_id = CAST(:tenant_id AS uuid){filters}
        ),
        keyword AS (
            SELECT id, content,
                   ts_rank(ts_content, plainto_tsquery('french', :query)) AS score,
                   ROW_NUMBER() OVER (
                       ORDER BY ts_rank(ts_content, plainto_tsquery('french', :query)) DESC
                   ) AS rank
            FROM memory_embeddings
            WHERE tenant_id = CAST(:tenant_id AS uuid)
              AND ts_content @@ plainto_tsquery('french', :query){filters}
        )
        SELECT
            COALESCE(s.id, k.id) AS id,
            COALESCE(s.content, k.content) AS content,
            s.score AS semantic_score,
            k.score AS keyword_score,
            COALESCE(1.0 / ({RRF_K} + s.rank), 0)
                + COALESCE(1.0 / ({RRF_K} + k.rank), 0) AS rrf_score
        FROM semantic s
        FULL OUTER JOIN keyword k ON s.id = k.id
        ORDER BY rrf_score DESC
        LIMIT :limit
    """)

    result = await session.execute(sql, params)
    rows = result.all()

    logger.info(
        "hybrid_search",
        extra={
            "data": json.dumps(
                [
                    {
                        "content": r.content[:80],
                        "semantic_score": float(r.semantic_score) if r.semantic_score is not None else None,
                        "keyword_score": float(r.keyword_score) if r.keyword_score is not None else None,
                        "rrf_score": float(r.rrf_score),
                    }
                    for r in rows
                ],
            ),
        },
    )

    return [r.content for r in rows]
