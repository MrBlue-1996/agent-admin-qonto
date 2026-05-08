import os

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.main import app
from src.models import Base


@pytest.fixture
async def client() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def db_session() -> AsyncSession:
    # Use the real DATABASE_URL (Postgres+pgvector) when available — the
    # MemoryEmbedding table has a tsvector computed column that SQLite cannot
    # create. Fall back to SQLite for tests that don't touch that table.
    db_url = os.environ.get("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    engine = create_async_engine(db_url, echo=False)
    is_postgres = db_url.startswith("postgresql")

    async with engine.begin() as conn:
        if is_postgres:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        if is_postgres:
            # Match SQLite's permissive default — many tests insert child rows
            # (ConversationMessage, Subscription, ClientContext, etc.) referencing
            # a freshly-generated tenant UUID without first inserting the parent
            # Tenant. This works in SQLite (FKs disabled by default) but fails
            # in Postgres. Setting session_replication_role = replica disables
            # FK enforcement for this session only, so tests behave the same
            # under both backends.
            await session.execute(text("SET session_replication_role = replica"))
        yield session

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()
