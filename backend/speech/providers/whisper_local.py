# Dependencies:
# - httpx: Async HTTP client for calling the Whisper.cpp HTTP server at :8178
#   (chosen over requests/aiohttp per project constraints)
# - asyncio: to_thread for CPU-bound work that would otherwise block the event loop
# - wave / io: Standard library audio helpers for building the multipart payload
# - speech.base: Shared abstract types — no circular imports

from __future__ import annotations

import asyncio
import io
import wave
from typing import AsyncIterator, Optional

import httpx

from speech.base import SpeechTranscriberBase, TranscriptChunk, TranscriptResult

_WHISPER_SERVER = "http://localhost:8178"
_TRANSCRIBE_ENDPOINT = f"{_WHISPER_SERVER}/inference"

# Minimum silence-padded buffer size to accumulate before sending to the
# local Whisper server.  Whisper accuracy drops sharply on very short clips.
_MIN_STREAM_BYTES = 16_000 * 2 * 1  # 1 second of 16kHz 16-bit mono


class WhisperLocalTranscriber(SpeechTranscriberBase):
    """
    Wraps the Whisper.cpp HTTP server (default port 8178).

    The server exposes a whisper-compatible /inference endpoint that accepts
    a WAV file upload.  Since Whisper.cpp does not stream, transcribe_stream
    accumulates audio into a buffer and flushes periodically.
    """

    def __init__(self, config: object) -> None:
        self._config = config
        self._client: Optional[httpx.AsyncClient] = None
        self._stream_buffer = bytearray()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=60.0)
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # SpeechTranscriberBase contract
    # ------------------------------------------------------------------

    def get_provider_name(self) -> str:
        return "whisper_local"

    def validate_config(self, config: dict) -> bool:
        # No API key required; just verify the server is reachable lazily.
        return True

    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        """
        Accumulates incoming PCM chunks.  When the buffer crosses the
        minimum threshold it flushes to the Whisper server and yields a
        partial (non-final) TranscriptChunk, then clears the buffer.
        """
        self._stream_buffer.extend(audio_chunk)

        if len(self._stream_buffer) < _MIN_STREAM_BYTES:
            return

        pcm_snapshot = bytes(self._stream_buffer)
        self._stream_buffer.clear()

        result = await self._transcribe_pcm(pcm_snapshot, sample_rate)
        if result.full_text.strip():
            # Emit a single non-final chunk per flush
            yield TranscriptChunk(
                text=result.full_text,
                is_final=False,
                speaker_id=None,
                confidence=1.0,
                start_ms=result.chunks[0].start_ms if result.chunks else 0,
                end_ms=result.chunks[-1].end_ms if result.chunks else 0,
            )

    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        """Reads a WAV/MP3 file and sends it to the Whisper.cpp server."""
        with open(audio_path, "rb") as fh:
            audio_bytes = fh.read()

        return await self._post_to_whisper_server(audio_bytes, audio_path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _transcribe_pcm(
        self, pcm: bytes, sample_rate: int
    ) -> TranscriptResult:
        """Wraps raw PCM bytes in a WAV container and sends to server."""
        wav_bytes = await asyncio.to_thread(
            _pcm_to_wav, pcm, sample_rate, channels=1, sample_width=2
        )
        return await self._post_to_whisper_server(wav_bytes, "audio.wav")

    async def _post_to_whisper_server(
        self, audio_bytes: bytes, filename: str
    ) -> TranscriptResult:
        client = await self._ensure_client()
        try:
            response = await client.post(
                _TRANSCRIBE_ENDPOINT,
                files={"file": (filename, audio_bytes, "audio/wav")},
                data={"response_format": "json"},
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"Whisper server returned {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except httpx.RequestError as exc:
            raise RuntimeError(
                f"Cannot reach Whisper.cpp server at {_WHISPER_SERVER}. "
                "Is the backend running?"
            ) from exc

        # Whisper.cpp JSON: {"text": "...", "segments": [...]}
        full_text: str = payload.get("text", "").strip()
        raw_segments: list[dict] = payload.get("segments", [])

        chunks: list[TranscriptChunk] = [
            TranscriptChunk(
                text=seg.get("text", "").strip(),
                is_final=True,
                speaker_id=None,
                confidence=seg.get("avg_logprob", 0.0),
                start_ms=int(seg.get("start", 0) * 1000),
                end_ms=int(seg.get("end", 0) * 1000),
            )
            for seg in raw_segments
        ]

        if not chunks and full_text:
            chunks = [
                TranscriptChunk(
                    text=full_text,
                    is_final=True,
                    speaker_id=None,
                    confidence=1.0,
                    start_ms=0,
                    end_ms=0,
                )
            ]

        duration_ms = (
            chunks[-1].end_ms if chunks else None
        )
        return TranscriptResult(
            chunks=chunks,
            full_text=full_text,
            language=payload.get("language"),
            duration_ms=duration_ms,
        )


def _pcm_to_wav(
    pcm: bytes, sample_rate: int, channels: int, sample_width: int
) -> bytes:
    """Pure function — safe to run in a thread pool."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()
