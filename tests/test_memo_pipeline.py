"""Tests for the voice memo -> RAG pipeline."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.fixture
def mock_session():
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    return session


@pytest.fixture
def tenant_id():
    return uuid.uuid4()


# ---------------------------------------------------------------------------
# Full pipeline: transcription -> should_index -> extract_entities -> index_text
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_pipeline_with_rich_entities(mock_session, tenant_id):
    """Regex extracts enough entities -> no LLM fallback, index_text called with metadata."""
    transcription = "devis 500 euros pour le client ACME livraison le 15/06"

    with (
        patch("src.telegram.handlers.index_text", new=AsyncMock()) as mock_index,
        patch("src.telegram.handlers.extract_metadata_with_summary") as mock_llm,
        patch("src.telegram.handlers.anthropic") as mock_anthropic,
    ):
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="Note : devis ACME 500 EUR")]
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_anthropic.AsyncAnthropic.return_value = mock_client

        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, transcription)

    assert result is not None
    assert "Note" in result
    mock_index.assert_called_once()
    call_kwargs = mock_index.call_args.kwargs
    assert call_kwargs["amount"] == 500.0
    assert call_kwargs["currency"] == "EUR"
    assert call_kwargs["client_name"] == "ACME"
    assert call_kwargs["source_type"] == "voice_memo"
    mock_llm.assert_not_called()


# ---------------------------------------------------------------------------
# LLM fallback path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_fallback_when_regex_sparse(mock_session, tenant_id):
    """Regex returns <=1 key -> LLM extractor called as fallback."""
    transcription = "Il faut rappeler le fournisseur pour confirmer la commande de bureaux"

    with (
        patch("src.telegram.handlers.index_text", new=AsyncMock()) as mock_index,
        patch(
            "src.telegram.handlers.extract_metadata_with_summary",
            new=AsyncMock(
                return_value={
                    "client_name": "Fournisseur X",
                    "source_type": "reminder",
                    "summary": "Rappeler le fournisseur pour la commande de bureaux",
                }
            ),
        ) as mock_llm,
    ):
        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, transcription)

    mock_llm.assert_called_once_with(transcription)
    mock_index.assert_called_once()
    call_kwargs = mock_index.call_args.kwargs
    assert call_kwargs["client_name"] == "Fournisseur X"
    assert call_kwargs["source_type"] == "reminder"
    assert result is not None
    assert "Rappeler" in result


@pytest.mark.asyncio
async def test_llm_summary_used_when_available(mock_session, tenant_id):
    """When LLM returns a summary, it is used instead of calling Anthropic again."""
    transcription = "Penser à envoyer le rapport trimestriel au board cette semaine"

    with (
        patch("src.telegram.handlers.index_text", new=AsyncMock()),
        patch(
            "src.telegram.handlers.extract_metadata_with_summary",
            new=AsyncMock(return_value={"summary": "Envoyer rapport trimestriel au board"}),
        ),
        patch("src.telegram.handlers.anthropic") as mock_anthropic,
    ):
        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, transcription)

    assert result == "Note : Envoyer rapport trimestriel au board"
    mock_anthropic.AsyncAnthropic.return_value.messages.create.assert_not_called()


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_chunking_splits_long_text():
    """Text > 2000 chars is split into multiple chunks, each indexed."""
    from src.rag.indexer import MAX_CHUNK_SIZE

    long_text = "A" * (MAX_CHUNK_SIZE + 500)
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    tid = uuid.uuid4()
    fake_embedding = [0.0] * 1536

    with patch("src.rag.indexer.generate_embedding", AsyncMock(return_value=fake_embedding)):
        from src.rag.indexer import index_text

        await index_text(session, tid, long_text, source_type="voice_memo")

    assert session.add.call_count == 2
    first_chunk = session.add.call_args_list[0][0][0]
    second_chunk = session.add.call_args_list[1][0][0]
    assert len(first_chunk.content) == MAX_CHUNK_SIZE
    assert len(second_chunk.content) == 500
    assert first_chunk.source_type == "voice_memo"
    assert second_chunk.source_type == "voice_memo"
    session.commit.assert_called_once()


@pytest.mark.asyncio
async def test_no_chunking_for_short_text():
    """Text <= 2000 chars produces exactly one record."""
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    tid = uuid.uuid4()
    fake_embedding = [0.0] * 1536

    with patch("src.rag.indexer.generate_embedding", AsyncMock(return_value=fake_embedding)):
        from src.rag.indexer import index_text

        await index_text(session, tid, "Short text")

    assert session.add.call_count == 1


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_index_text_without_metadata():
    """index_text without metadata kwargs still works (backward compatibility)."""
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    tid = uuid.uuid4()
    fake_embedding = [0.0] * 1536

    with patch("src.rag.indexer.generate_embedding", AsyncMock(return_value=fake_embedding)):
        from src.rag.indexer import index_text

        await index_text(session, tid, "Budget 5000 euros")

    added_obj = session.add.call_args[0][0]
    assert added_obj.content == "Budget 5000 euros"
    assert added_obj.tenant_id == tid
    assert added_obj.source_type is None
    assert added_obj.client_name is None
    session.commit.assert_called_once()


@pytest.mark.asyncio
async def test_index_text_with_metadata():
    """index_text with metadata kwargs populates the columns."""
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    tid = uuid.uuid4()
    fake_embedding = [0.0] * 1536

    with patch("src.rag.indexer.generate_embedding", AsyncMock(return_value=fake_embedding)):
        from src.rag.indexer import index_text

        await index_text(
            session,
            tid,
            "devis ACME",
            source_type="voice_memo",
            client_name="ACME",
            amount=500.0,
            currency="EUR",
        )

    added_obj = session.add.call_args[0][0]
    assert added_obj.source_type == "voice_memo"
    assert added_obj.client_name == "ACME"
    assert added_obj.amount == 500.0
    assert added_obj.currency == "EUR"


# ---------------------------------------------------------------------------
# should_index=False skips everything
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_should_index_false_skips_pipeline(mock_session, tenant_id):
    """When should_index returns False, nothing is indexed and None is returned."""
    with (
        patch("src.telegram.handlers.index_text") as mock_index,
        patch("src.telegram.handlers.extract_metadata_with_summary") as mock_llm,
    ):
        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, "ok merci")

    assert result is None
    mock_index.assert_not_called()
    mock_llm.assert_not_called()


# ---------------------------------------------------------------------------
# extract_entities unit tests
# ---------------------------------------------------------------------------


def test_extract_entities_amount_and_currency():
    from src.rag.entity_detector import extract_entities

    result = extract_entities("facture de 1200 euros")
    assert result["amount"] == 1200.0
    assert result["currency"] == "EUR"


def test_extract_entities_date():
    from src.rag.entity_detector import extract_entities

    result = extract_entities("livraison le 15/06")
    assert result["reference_date"].endswith("-06-15")


def test_extract_entities_client_name():
    from src.rag.entity_detector import extract_entities

    result = extract_entities("Rendez-vous avec le client ACME Industries")
    assert result["client_name"] == "ACME Industries"


def test_extract_entities_empty_text():
    from src.rag.entity_detector import extract_entities

    result = extract_entities("bonjour tout le monde")
    assert result == {}


# ---------------------------------------------------------------------------
# Existing tests (updated for new pipeline)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memo_indexed_when_business_entity(mock_session, tenant_id):
    """Voice with business entity -> indexed in RAG + summary returned."""
    with (
        patch("src.telegram.handlers.index_text", new=AsyncMock()) as mock_index,
        patch("src.telegram.handlers.anthropic") as mock_anthropic,
        patch(
            "src.telegram.handlers.extract_metadata_with_summary",
            new=AsyncMock(return_value={"summary": "RDV KADO, budget 5K"}),
        ),
    ):
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="Note : RDV KADO, budget 5K")]
        mock_client = AsyncMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)
        mock_anthropic.AsyncAnthropic.return_value = mock_client

        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, "RDV KADO budget 5000 euros")

    assert result is not None
    assert "Note" in result
    mock_index.assert_called_once()


@pytest.mark.asyncio
async def test_short_message_not_indexed(mock_session, tenant_id):
    """Short message without entity -> not indexed, returns None."""
    with patch("src.telegram.handlers.index_text") as mock_index:
        from src.telegram.handlers import process_voice_memo

        result = await process_voice_memo(mock_session, tenant_id, "ok merci")

    assert result is None
    mock_index.assert_not_called()
