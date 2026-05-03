# Dependencies:
# - deepgram-sdk: Official Deepgram Python SDK — WebSocket live transcription.
#   Add to requirements: deepgram-sdk>=3.0.0
# - httpx: Used for the REST /listen endpoint in transcribe_file.
# - asyncio: Event-driven WebSocket result handling via asyncio.Queue.
# - speech.base: Shared abstract types.

from __future__ import annotations

import asyncio
import io
import wave
from typing import AsyncIterator, Optional

import httpx

from speech.base import SpeechTranscriberBase, TranscriptChunk, TranscriptResult

_DEEPGRAM_REST_URL = "https://api.deepgram.com/v1/listen"
_DEEPGRAM_WS_URL = "wss://api.deepgram.com/v1/listen"


class DeepgramTranscriber(SpeechTranscriberBase):
    """
    Real-time STT via Deepgram's WebSocket streaming API.

    transcribe_stream: opens a Deepgram LiveClient for the duration of a
      recording session; audio chunks are pushed and results received asynchronously.
    transcribe_file: uses Deepgram's synchronous REST /listen endpoint.

    Connection lifecycle: call close() (or use as async context manager) to
    cleanly finish the live session.
    """

    def __init__(self, config: object) -> None:
        self._config = config
        api_key: str = getattr(config, "api_key", None) or ""
        language: Optional[str] = getattr(config, "language", None)

        self._api_key = api_key
        self._language = language or "en-US"
        self._http_client: Optional[httpx.AsyncClient] = None

        # Live session state
        self._live_client: object = None  # deepgram LiveClient
        self._result_queue: asyncio.Queue[TranscriptChunk] = asyncio.Queue()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _ensure_http(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                headers={"Authorization": f"Token {self._api_key}"},
                timeout=120.0,
            )
        return self._http_client

    async def _ensure_live_client(self) -> None:
        if self._live_client is not None:
            return

        try:
            from deepgram import DeepgramClient, LiveTranscriptionEvents, LiveOptions
        except ImportError as exc:
            raise ImportError(
                "deepgram-sdk is required for DeepgramTranscriber. "
                "Install it with: pip install deepgram-sdk>=3.0.0"
            ) from exc

        dg = DeepgramClient(self._api_key)
        live = dg.listen.asynclive.v("1")

        options = LiveOptions(
            model="nova-2",
            language=self._language,
            punctuate=True,
            interim_results=True,
            utterance_end_ms="1000",
            vad_events=False,
        )

        # Wire callbacks into our asyncio queue
        async def _on_message(_, result: object, **__: object) -> None:
            try:
                sentence = result.channel.alternatives[0]  # type: ignore[attr-defined]
                if not sentence.transcript:
                    return
                is_final: bool = result.is_final  # type: ignore[attr-defined]
                words = getattr(sentence, "words", []) or []
                start_ms = int(words[0].start * 1000) if words else 0
                end_ms = int(words[-1].end * 1000) if words else 0
                chunk = TranscriptChunk(
                    text=sentence.transcript,
                    is_final=is_final,
                    speaker_id=None,
                    confidence=getattr(sentence, "confidence", 1.0),
                    start_ms=start_ms,
                    end_ms=end_ms,
                )
                await self._result_queue.put(chunk)
            except Exception:
                pass

        live.on(LiveTranscriptionEvents.Transcript, _on_message)

        await live.start(options)
        self._live_client = live

    async def close(self) -> None:
        if self._live_client is not None:
            try:
                await self._live_client.finish()  # type: ignore[attr-defined]
            except Exception:
                pass
            self._live_client = None
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    # ------------------------------------------------------------------
    # SpeechTranscriberBase contract
    # ------------------------------------------------------------------

    def get_provider_name(self) -> str:
        return "deepgram"

    def validate_config(self, config: dict) -> bool:
        if not config.get("api_key"):
            raise ValueError("Deepgram requires api_key")
        return True

    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        await self._ensure_live_client()
        await self._live_client.send(audio_chunk)  # type: ignore[attr-defined]

        # Drain any results the callback already queued
        while not self._result_queue.empty():
            yield await self._result_queue.get()

    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        with open(audio_path, "rb") as fh:
            audio_bytes = fh.read()

        client = await self._ensure_http()
        response = await client.post(
            _DEEPGRAM_REST_URL,
            content=audio_bytes,
            headers={"Content-Type": "audio/wav"},
            params={
                "model": "nova-2",
                "language": self._language,
                "punctuate": "true",
                "utterances": "true",
                "words": "true",
            },
        )
        response.raise_for_status()
        payload = response.json()

        results = payload.get("results", {})
        channels = results.get("channels", [{}])
        alternatives = channels[0].get("alternatives", [{}]) if channels else [{}]
        best = alternatives[0] if alternatives else {}

        full_text: str = best.get("transcript", "").strip()
        words: list[dict] = best.get("words", [])

        # Build sentence-level chunks from word timings
        chunks: list[TranscriptChunk] = []
        sentence_words: list[dict] = []
        for w in words:
            sentence_words.append(w)
            if w.get("word", "").endswith((".", "?", "!")):
                chunks.append(_words_to_chunk(sentence_words, is_final=True))
                sentence_words = []
        if sentence_words:
            chunks.append(_words_to_chunk(sentence_words, is_final=True))

        if not chunks and full_text:
            chunks = [
                TranscriptChunk(
                    text=full_text,
                    is_final=True,
                    speaker_id=None,
                    confidence=best.get("confidence", 1.0),
                    start_ms=0,
                    end_ms=0,
                )
            ]

        return TranscriptResult(
            chunks=chunks,
            full_text=full_text,
            language=payload.get("metadata", {}).get("language"),
            duration_ms=chunks[-1].end_ms if chunks else None,
        )


def _words_to_chunk(words: list[dict], is_final: bool) -> TranscriptChunk:
    text = " ".join(w.get("word", "") for w in words)
    confidence = sum(w.get("confidence", 1.0) for w in words) / len(words)
    return TranscriptChunk(
        text=text,
        is_final=is_final,
        speaker_id=None,
        confidence=confidence,
        start_ms=int(words[0].get("start", 0) * 1000),
        end_ms=int(words[-1].get("end", 0) * 1000),
    )
