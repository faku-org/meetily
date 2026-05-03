# Dependencies:
# - abc: Standard library ABC and abstractmethod for interface contracts
# - typing: AsyncIterator, Optional for type annotations
# - pydantic: BaseModel for validated data containers (already in requirements.txt)
# - asyncio: Async context manager support for provider lifecycle

from abc import ABC, abstractmethod
from typing import Optional, AsyncIterator, AsyncGenerator
from pydantic import BaseModel


class TranscriptChunk(BaseModel):
    """A single unit of transcribed speech, partial or final."""
    text: str
    is_final: bool
    speaker_id: Optional[str] = None
    confidence: float
    start_ms: int
    end_ms: int


class TranscriptResult(BaseModel):
    """Complete transcription result from a full audio file."""
    chunks: list[TranscriptChunk]
    full_text: str
    language: Optional[str] = None
    duration_ms: Optional[int] = None


class SpeechTranscriberBase(ABC):
    """
    Abstract base for all STT provider adapters.

    Each concrete implementation handles its own connection lifecycle.
    Use as an async context manager when the provider needs a persistent
    WebSocket or HTTP session:

        async with factory.create(config) as t:
            async for chunk in t.transcribe_stream(audio, 16000):
                ...
    """

    @abstractmethod
    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        """Yields partial transcriptions as audio chunks arrive."""
        ...

    @abstractmethod
    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        """Transcribes a complete audio file and returns all chunks."""
        ...

    @abstractmethod
    def get_provider_name(self) -> str:
        """Short identifier for this provider, e.g. 'whisper_local'."""
        ...

    @abstractmethod
    def validate_config(self, config: dict) -> bool:
        """
        Checks required fields before any network call.
        Raises ValueError with a descriptive message if invalid.
        Returns True if valid.
        """
        ...

    async def close(self) -> None:
        """Release resources (open sockets, HTTP sessions). Override as needed."""

    async def __aenter__(self) -> "SpeechTranscriberBase":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()


class SpeechTranscriberFactory:
    """
    Instantiates the correct STT adapter from a SpeechPipelineConfig.
    Imports are deferred to avoid loading unused heavy dependencies.
    """

    @staticmethod
    def create(config: "SpeechPipelineConfig") -> SpeechTranscriberBase:  # type: ignore[name-defined]
        match config.provider:
            case "whisper_local":
                from speech.providers.whisper_local import WhisperLocalTranscriber
                return WhisperLocalTranscriber(config)
            case "deepgram":
                from speech.providers.deepgram import DeepgramTranscriber
                return DeepgramTranscriber(config)
            case "assemblyai":
                from speech.providers.assemblyai import AssemblyAITranscriber
                return AssemblyAITranscriber(config)
            case "openai_whisper":
                from speech.providers.openai_whisper import OpenAIWhisperTranscriber
                return OpenAIWhisperTranscriber(config)
            case _:
                raise ValueError(f"Unknown STT provider: {config.provider}")
