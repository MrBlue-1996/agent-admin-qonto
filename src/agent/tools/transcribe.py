import asyncio
import io
import uuid
from functools import lru_cache

from openai import AsyncOpenAI

from src.config import settings
from src.observability.llm_usage import record_openai_transcription


@lru_cache(maxsize=1)
def _client() -> AsyncOpenAI:
    return AsyncOpenAI(api_key=settings.openai_api_key)


async def transcribe_voice(
    audio_bytes: bytes,
    file_ext: str = "ogg",
    *,
    tenant_id: uuid.UUID | None = None,
) -> str:
    audio_file = io.BytesIO(audio_bytes)
    audio_file.name = f"voice.{file_ext}"
    # `verbose_json` gives us `.duration` (seconds), needed for token cost
    # accounting since Whisper is billed by audio minute.
    response = await _client().audio.transcriptions.create(
        model="whisper-1",
        file=audio_file,
        language="fr",
        response_format="verbose_json",
    )
    try:
        duration = float(getattr(response, "duration", 0) or 0)
    except (TypeError, ValueError):
        duration = 0.0
    asyncio.create_task(
        record_openai_transcription(duration, tenant_id=tenant_id, context="voice_message")
    )
    return response.text
