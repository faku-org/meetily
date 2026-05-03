# Dependencies:
# - httpx: Async multipart/form-data POST to openai /v1/audio/transcriptions.
#   Chosen over the openai SDK to honour the project's "httpx only" constraint.
# - asyncio: to_thread for buffer accumulation work to avoid blocking.
# - speech.base: Shared abstract types.

from __future__ import annotations

import asyncio
import io
import wave
from typing import AsyncIterator, Optional

import httpx

from speech.base import SpeechTranscriberBase, TranscriptChunk, TranscriptResult

_OPENAI_TRANSCRIPTIONS_URL = "https://api.openai.com/v1/audio/transcriptions"
_MIN_STREAM_BYTES = 16_000 * 2 * 2  # 2 seconds of 16kHz 16-bit mono


class OpenAIWhisperTranscriber(SpeechTranscriberBase):
    """
    STT via OpenAI's Whisper REST endpoint (POST /v1/audio/transcriptions).

    OpenAI Whisper is a batch API — there is no real streaming endpoint.
    transcribe_stream accumulates audio and flushes periodically, similar
    to the local Whisper adapter.

    Format: verbose_json is requested so we get word-level timestamps.
    """

    def __init__(self, config: object) -> None:
        self._config = config
        self._api_key: str = getattr(config, "api_key", None) or ""
        self._model: str = "whisper-1"
        self._language: Optional[str] = getattr(config, "language", None)
        self._client: Optional[httpx.AsyncClient] = None
        self._stream_buffer = bytearray()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=120.0,
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # SpeechTranscriberBase contract
    # ------------------------------------------------------------------

    def get_provider_name(self) -> str:
        return "openai_whisper"

    def validate_config(self, config: dict) -> bool:
        if not config.get("api_key"):
            raise ValueError("OpenAI Whisper requires api_key")
        return True

    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        self._stream_buffer.extend(audio_chunk)

        if len(self._stream_buffer) < _MIN_STREAM_BYTES:
            return

        pcm_snapshot = bytes(self._stream_buffer)
        self._stream_buffer.clear()

        wav_bytes = await asyncio.to_thread(
            _pcm_to_wav, pcm_snapshot, sample_rate, 1, 2
        )

        result = await self._post_audio(wav_bytes, "audio.wav")
        if result.full_text.strip():
            yield TranscriptChunk(
                text=result.full_text,
                is_final=False,
                speaker_id=None,
                confidence=1.0,
                start_ms=result.chunks[0].start_ms if result.chunks else 0,
                end_ms=result.chunks[-1].end_ms if result.chunks else 0,
            )

    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        with open(audio_path, "rb") as fh:
            audio_bytes = fh.read()
        return await self._post_audio(audio_bytes, audio_path.split("/")[-1])

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _post_audio(
        self, audio_bytes: bytes, filename: str
    ) -> TranscriptResult:
        client = await self._ensure_client()

        data: dict[str, str] = {
            "model": self._model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": "word",
        }
        if self._language:
            data["language"] = self._language

        try:
            response = await client.post(
                _OPENAI_TRANSCRIPTIONS_URL,
                files={"file": (filename, audio_bytes, "audio/wav")},
                data=data,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"OpenAI Whisper returned {exc.response.status_code}: "
                f"{exc.response.text}"
            ) from exc

        payload = response.json()
        full_text: str = payload.get("text", "").strip()
        segments: list[dict] = payload.get("segments", [])
        words: list[dict] = payload.get("words", [])

        if words:
            chunks = [
                TranscriptChunk(
                    text=w.get("word", ""),
                    is_final=True,
                    speaker_id=None,
                    confidence=1.0,
                    start_ms=int(w.get("start", 0) * 1000),
                    end_ms=int(w.get("end", 0) * 1000),
                )
                for w in words
            ]
        elif segments:
            chunks = [
                TranscriptChunk(
                    text=seg.get("text", "").strip(),
                    is_final=True,
                    speaker_id=None,
                    confidence=1.0,
                    start_ms=int(seg.get("start", 0) * 1000),
                    end_ms=int(seg.get("end", 0) * 1000),
                )
                for seg in segments
            ]
        else:
            chunks = [
                TranscriptChunk(
                    text=full_text,
                    is_final=True,
                    speaker_id=None,
                    confidence=1.0,
                    start_ms=0,
                    end_ms=0,
                )
            ] if full_text else []

        return TranscriptResult(
            chunks=chunks,
            full_text=full_text,
            language=payload.get("language"),
            duration_ms=int(payload.get("duration", 0) * 1000) or None,
        )


def _pcm_to_wav(pcm: bytes, sample_rate: int, channels: int, sample_width: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()
