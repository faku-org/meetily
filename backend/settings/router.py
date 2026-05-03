# Dependencies:
# - fastapi: APIRouter, HTTPException, status for endpoint definitions.
# - pydantic: ValidationError for config validation error reporting.
# - httpx: Used indirectly through provider adapters during test endpoints.
# - settings.schema: AppSettings, SpeechPipelineConfig, LLMProviderConfig,
#   load_settings, save_settings.
# - speech.base: SpeechTranscriberFactory for test endpoint.
# - llm.base: LLMProviderFactory for test endpoint.
#
# To register in main.py:
#   from settings.router import settings_router
#   app.include_router(settings_router)

from __future__ import annotations

import io
import logging
import struct
import wave
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import ValidationError

from settings.schema import (
    AppSettings,
    LLMProviderConfig,
    SpeechPipelineConfig,
    load_settings,
    save_settings,
)

logger = logging.getLogger(__name__)
settings_router = APIRouter(prefix="/settings", tags=["settings"])


# ---------------------------------------------------------------------------
# Speech endpoints
# ---------------------------------------------------------------------------

@settings_router.get("/speech", response_model=None)
async def get_speech_settings() -> dict:
    """Returns the current speech pipeline config with api_key masked."""
    settings = load_settings()
    return settings.speech.masked().model_dump()


@settings_router.put("/speech", response_model=None)
async def update_speech_settings(body: dict) -> dict:
    """Validates and persists speech pipeline config."""
    try:
        new_speech = SpeechPipelineConfig.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    settings = load_settings()

    # Preserve existing api_key / hf_token if the request sends masked values
    if new_speech.api_key == "***":
        new_speech = new_speech.model_copy(update={"api_key": settings.speech.api_key})
    if new_speech.hf_token == "***":
        new_speech = new_speech.model_copy(update={"hf_token": settings.speech.hf_token})

    settings.speech = new_speech
    save_settings(settings)
    return new_speech.masked().model_dump()


@settings_router.post("/speech/test", response_model=None)
async def test_speech_connection() -> dict:
    """
    Sends a 1-second silence audio chunk to verify the STT provider is reachable.
    Returns {"ok": true} or {"ok": false, "error": "..."}.
    """
    settings = load_settings()
    config = settings.speech

    # Validate required fields before any network call
    required: dict = config.model_dump()
    try:
        from speech.base import SpeechTranscriberFactory
        transcriber = SpeechTranscriberFactory.create(config)
        transcriber.validate_config(required)
    except (ImportError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}

    # 1 second of 16kHz 16-bit mono silence
    silence_pcm = b"\x00\x00" * 16_000
    wav_bytes = _make_wav(silence_pcm, 16_000, 1, 2)

    import tempfile
    import os

    tmp_path: str = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(wav_bytes)
            tmp_path = tmp.name

        async with transcriber:
            result = await transcriber.transcribe_file(tmp_path)

        return {"ok": True, "provider": config.provider, "sample_text": result.full_text}
    except Exception as exc:
        logger.warning("Speech test failed: %s", exc)
        return {"ok": False, "error": str(exc)}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ---------------------------------------------------------------------------
# LLM endpoints
# ---------------------------------------------------------------------------

@settings_router.get("/llm", response_model=None)
async def get_llm_settings() -> dict:
    """Returns the current LLM provider config with api_key masked."""
    settings = load_settings()
    return settings.llm.masked().model_dump()


@settings_router.put("/llm", response_model=None)
async def update_llm_settings(body: dict) -> dict:
    """Validates and persists LLM provider config."""
    try:
        new_llm = LLMProviderConfig.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(),
        ) from exc

    settings = load_settings()

    if new_llm.api_key == "***":
        new_llm = new_llm.model_copy(update={"api_key": settings.llm.api_key})

    settings.llm = new_llm
    save_settings(settings)
    return new_llm.masked().model_dump()


@settings_router.post("/llm/test", response_model=None)
async def test_llm_connection() -> dict:
    """
    Sends a minimal completion request to verify the LLM config works.
    Returns {"ok": true, "model": "..."} or {"ok": false, "error": "..."}.
    """
    settings = load_settings()
    config = settings.llm

    try:
        from llm.base import LLMProviderFactory, LLMConfig, ChatMessage
        provider = LLMProviderFactory.create(config)
        provider.validate_config(config.model_dump())
    except (ImportError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}

    try:
        llm_cfg = LLMConfig(
            model=config.model,
            max_tokens=16,
            temperature=0.0,
        )
        messages = [ChatMessage(role="user", content="Reply with the single word: ok")]
        async with provider:
            response = await provider.complete(messages, llm_cfg)
        return {"ok": True, "model": response.model, "response": response.content.strip()}
    except Exception as exc:
        logger.warning("LLM test failed: %s", exc)
        return {"ok": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _make_wav(pcm: bytes, sample_rate: int, channels: int, sample_width: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()
