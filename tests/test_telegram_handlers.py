import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.telegram.handlers import handle_message, handle_start, handle_voice

FAKE_TENANT_ID = uuid.uuid4()


def _make_fake_tenant():
    tenant = MagicMock()
    tenant.id = FAKE_TENANT_ID
    tenant.onboarding_step = "active"
    return tenant


@pytest.mark.asyncio
async def test_start_sends_welcome() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Test"
    update.effective_user.id = 42
    update.effective_chat.id = 123
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_start(update, context)

    context.bot.send_message.assert_called_once()
    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "Bienvenue" in call_kwargs["text"]
    assert "Test" in call_kwargs["text"]


@pytest.mark.asyncio
async def test_start_sends_to_correct_chat() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Alice"
    update.effective_user.id = 43
    update.effective_chat.id = 456
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_start(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert call_kwargs["chat_id"] == 456


@pytest.mark.asyncio
async def test_start_welcome_contains_assistant_mention() -> None:
    update = MagicMock()
    update.effective_user.first_name = "Bob"
    update.effective_user.id = 44
    update.effective_chat.id = 789
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_start(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert "assistant Qonto" in call_kwargs["text"]


@pytest.mark.asyncio
async def test_handle_message_calls_agent_and_replies() -> None:
    update = MagicMock()
    update.message.text = "Bonjour"
    update.effective_chat.id = 123
    update.effective_user.id = 42
    update.effective_user.first_name = "Alice"
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value="Réponse agent")),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
        patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=False)),
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_message(update, context)

    context.bot.send_message.assert_called_once()
    call_kwargs = context.bot.send_message.call_args.kwargs
    assert call_kwargs["text"] == "Réponse agent"
    assert call_kwargs["parse_mode"] == "HTML"


@pytest.mark.asyncio
async def test_handle_message_converts_markdown_to_html() -> None:
    update = MagicMock()
    update.message.text = "ping"
    update.effective_chat.id = 1
    update.effective_user.id = 2
    update.effective_user.first_name = "Tester"
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()
    agent_reply = "Utilise `search_memo` pour **important**."

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value=agent_reply)),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
        patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=False)),
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_message(update, context)

    sent = context.bot.send_message.call_args.kwargs
    assert sent["parse_mode"] == "HTML"
    assert "<code>search_memo</code>" in sent["text"]
    assert "<b>important</b>" in sent["text"]
    assert "`" not in sent["text"]
    assert "**" not in sent["text"]


@pytest.mark.asyncio
async def test_handle_voice_prefixes_transcription_for_agent() -> None:
    update = MagicMock()
    update.message.text = None
    update.message.voice.file_id = "voice-file-id"
    update.message.audio = None
    update.effective_chat.id = 321
    update.effective_user.id = 11
    update.effective_user.first_name = "Vox"

    fake_file = MagicMock()
    fake_file.download_as_bytearray = AsyncMock(return_value=bytearray(b"audio"))

    context = MagicMock()
    context.bot.send_message = AsyncMock()
    context.bot.get_file = AsyncMock(return_value=fake_file)

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()
    transcription = "crée-moi un devis pour Basket à 1500 euros HT"
    agent_reply = "Ok, je crée le devis pour Basket à 1500€ HT"

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.transcribe_voice", new=AsyncMock(return_value=transcription)),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value=agent_reply)) as mock_run_agent,
        patch(
            "src.telegram.handlers._index_voice_transcription_safe",
            new=AsyncMock(return_value=None),
        ),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_voice(update, context)

    # Agent receives the transcription with the [Note vocale] prefix so it knows
    # the message is a voice transcription (per system prompt rule 8).
    mock_run_agent.assert_called_once()
    assert mock_run_agent.call_args.args[2] == f"[Note vocale] {transcription}"

    sent = context.bot.send_message.call_args.kwargs
    assert sent["chat_id"] == 321
    assert sent["parse_mode"] == "HTML"
    assert sent["text"] == agent_reply


@pytest.mark.asyncio
async def test_handle_message_sends_to_correct_chat() -> None:
    update = MagicMock()
    update.message.text = "Hello"
    update.effective_chat.id = 999
    update.effective_user.id = 7
    update.effective_user.first_name = "Bob"
    context = MagicMock()
    context.bot.send_message = AsyncMock()

    fake_tenant = _make_fake_tenant()
    fake_user = MagicMock()

    with (
        patch("src.telegram.handlers.get_or_create_tenant", new=AsyncMock(return_value=(fake_tenant, fake_user))),
        patch("src.telegram.handlers.run_agent", new=AsyncMock(return_value="OK")),
        patch("src.telegram.handlers.async_session_factory") as mock_factory,
        patch("src.telegram.handlers.should_prompt_profile", new=AsyncMock(return_value=False)),
    ):
        mock_session = AsyncMock()
        mock_factory.return_value.__aenter__ = AsyncMock(return_value=mock_session)
        mock_factory.return_value.__aexit__ = AsyncMock(return_value=False)

        await handle_message(update, context)

    call_kwargs = context.bot.send_message.call_args.kwargs
    assert call_kwargs["chat_id"] == 999
