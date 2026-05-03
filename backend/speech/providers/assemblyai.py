# Dependencies:
# - websockets: Pure-Python WebSocket client; AssemblyAI real-time uses WSS.
#   Add to requirements: websockets>=12.0
# - httpx: REST upload for transcribe_file.
# - asyncio: Concurrent send/receive on the WebSocket.
# - speech.base: Shared abstract types.

from __future__ import annotations

import asyncio
import base64
import json
from typing import AsyncIterator, Optional

import httpx

from speech.base import SpeechTranscriberBase, TranscriptChunk, TranscriptResult

_AAI_REALTIME_URL = "wss://api.assemblyai.com/v2/realtime/ws"
_AAI_UPLOAD_URL = "https://api.assemblyai.com/v2/upload"
_AAI_TRANSCRIPT_URL = "https://api.assemblyai.com/v2/transcript"


class AssemblyAITranscriber(SpeechTranscriberBase):
    """
    Real-time STT via AssemblyAI's WebSocket streaming API.

    Sends 100ms PCM audio frames over WSS; AssemblyAI returns partial and
    final transcripts as JSON messages.

    transcribe_file: uploads the file to AssemblyAI then polls for completion
    (AssemblyAI REST does not return synchronously).
    """

    def __init__(self, config: object) -> None:
        self._config = config
        self._api_key: str = getattr(config, "api_key", None) or ""
        self._language: Optional[str] = getattr(config, "language", None)
        self._sample_rate: int = 16000

        self._ws: object = None  # websockets.WebSocketClientProtocol
        self._recv_task: Optional[asyncio.Task] = None  # type: ignore[type-arg]
        self._result_queue: asyncio.Queue[TranscriptChunk] = asyncio.Queue()
        self._http_client: Optional[httpx.AsyncClient] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _ensure_http(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                headers={
                    "authorization": self._api_key,
                    "content-type": "application/json",
                },
                timeout=120.0,
            )
        return self._http_client

    async def _ensure_ws(self, sample_rate: int) -> None:
        if self._ws is not None:
            return
        try:
            import websockets
        except ImportError as exc:
            raise ImportError(
                "websockets is required for AssemblyAITranscriber. "
                "Install it with: pip install websockets>=12.0"
            ) from exc

        url = (
            f"{_AAI_REALTIME_URL}"
            f"?sample_rate={sample_rate}"
            f"&encoding=pcm_s16le"
        )
        self._ws = await websockets.connect(  # type: ignore[attr-defined]
            url,
            extra_headers={"Authorization": self._api_key},
        )
        self._sample_rate = sample_rate

        # Background task drains incoming messages
        self._recv_task = asyncio.create_task(self._receive_loop())

    async def _receive_loop(self) -> None:
        try:
            async for raw in self._ws:  # type: ignore[union-attr]
                try:
                    msg: dict = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue

                msg_type = msg.get("message_type", "")
                if msg_type not in ("PartialTranscript", "FinalTranscript"):
                    continue

                text: str = msg.get("text", "").strip()
                if not text:
                    continue

                words: list[dict] = msg.get("words", [])
                start_ms = int(words[0].get("start", 0)) if words else 0
                end_ms = int(words[-1].get("end", 0)) if words else 0
                confidence = (
                    sum(w.get("confidence", 1.0) for w in words) / len(words)
                    if words
                    else 1.0
                )

                chunk = TranscriptChunk(
                    text=text,
                    is_final=(msg_type == "FinalTranscript"),
                    speaker_id=None,
                    confidence=confidence,
                    start_ms=start_ms,
                    end_ms=end_ms,
                )
                await self._result_queue.put(chunk)
        except Exception:
            pass

    async def close(self) -> None:
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
            try:
                await self._recv_task
            except asyncio.CancelledError:
                pass
        if self._ws is not None:
            try:
                await self._ws.close()  # type: ignore[union-attr]
            except Exception:
                pass
            self._ws = None
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    # ------------------------------------------------------------------
    # SpeechTranscriberBase contract
    # ------------------------------------------------------------------

    def get_provider_name(self) -> str:
        return "assemblyai"

    def validate_config(self, config: dict) -> bool:
        if not config.get("api_key"):
            raise ValueError("AssemblyAI requires api_key")
        return True

    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        await self._ensure_ws(sample_rate)

        # AssemblyAI real-time expects base64-encoded PCM in JSON
        payload = json.dumps({"audio_data": base64.b64encode(audio_chunk).decode()})
        await self._ws.send(payload)  # type: ignore[union-attr]

        # Drain buffered results
        while not self._result_queue.empty():
            yield await self._result_queue.get()

    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        client = await self._ensure_http()

        # 1. Upload
        with open(audio_path, "rb") as fh:
            upload_resp = await client.post(
                _AAI_UPLOAD_URL,
                content=fh.read(),
                headers={"content-type": "application/octet-stream"},
            )
        upload_resp.raise_for_status()
        audio_url: str = upload_resp.json()["upload_url"]

        # 2. Request transcription
        body: dict = {"audio_url": audio_url}
        if self._language:
            body["language_code"] = self._language

        transcript_resp = await client.post(_AAI_TRANSCRIPT_URL, json=body)
        transcript_resp.raise_for_status()
        transcript_id: str = transcript_resp.json()["id"]

        # 3. Poll until complete
        poll_url = f"{_AAI_TRANSCRIPT_URL}/{transcript_id}"
        while True:
            await asyncio.sleep(2)
            poll_resp = await client.get(poll_url)
            poll_resp.raise_for_status()
            data = poll_resp.json()
            status: str = data.get("status", "")
            if status == "completed":
                break
            if status == "error":
                raise RuntimeError(f"AssemblyAI error: {data.get('error')}")

        full_text: str = data.get("text", "").strip()
        words: list[dict] = data.get("words", [])

        chunks: list[TranscriptChunk] = [
            TranscriptChunk(
                text=w.get("text", ""),
                is_final=True,
                speaker_id=str(w["speaker"]) if w.get("speaker") else None,
                confidence=w.get("confidence", 1.0),
                start_ms=w.get("start", 0),
                end_ms=w.get("end", 0),
            )
            for w in words
        ]

        return TranscriptResult(
            chunks=chunks,
            full_text=full_text,
            language=data.get("language_code"),
            duration_ms=data.get("audio_duration", 0) * 1000 if data.get("audio_duration") else None,
        )
