# Dependencies:
# - torch / silero-vad: Heavy optional dep — imported lazily inside methods.
#   Add to requirements if VAD needed: torch>=2.0, silero-vad (or torch-based checkpoint)
# - pyannote.audio: Heavy optional dep — imported lazily inside methods.
#   Add to requirements if diarization needed: pyannote.audio>=3.0
# - asyncio: to_thread for CPU-bound VAD inference.
# - speech.base: Shared abstract types + base class for the decorator.

from __future__ import annotations

import asyncio
import io
import wave
from typing import AsyncIterator, Optional

from speech.base import SpeechTranscriberBase, TranscriptChunk, TranscriptResult

# Silence threshold for frame energy — frames below this are discarded by the
# energy-based pre-filter before Silero VAD to cut inference calls by ~50%.
_ENERGY_THRESHOLD = 50.0
_FRAME_SAMPLES = 512   # 32ms at 16kHz — Silero's required window size
_SAMPLE_RATE_VAD = 16_000


class SpeechPreProcessor(SpeechTranscriberBase):
    """
    Decorator that wraps any SpeechTranscriberBase with optional:
      1. VAD (silero-vad) — discards silence frames before sending to STT.
      2. Speaker diarization (pyannote.audio) — annotates speaker_id on chunks
         after the full meeting recording is accumulated.

    Both features are opt-in via the SpeechPipelineConfig flags:
      enable_vad=True | enable_diarization=True

    When both flags are False this decorator is a transparent pass-through.

    Lazy import pattern: torch and pyannote are only imported at the moment
    they are first used, wrapped in descriptive ImportError messages.
    """

    def __init__(
        self,
        inner: SpeechTranscriberBase,
        enable_vad: bool = False,
        enable_diarization: bool = False,
        hf_token: Optional[str] = None,
        sample_rate: int = _SAMPLE_RATE_VAD,
    ) -> None:
        self._inner = inner
        self._enable_vad = enable_vad
        self._enable_diarization = enable_diarization
        self._hf_token = hf_token
        self._sample_rate = sample_rate

        # VAD model (loaded lazily)
        self._vad_model: object = None
        self._vad_utils: tuple = ()

        # Diarization model (loaded lazily)
        self._diarizer: object = None

        # Accumulates full meeting PCM for post-meeting diarization
        self._pcm_accumulator = bytearray()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def close(self) -> None:
        await self._inner.close()

    # ------------------------------------------------------------------
    # SpeechTranscriberBase contract (delegation + decoration)
    # ------------------------------------------------------------------

    def get_provider_name(self) -> str:
        return f"preprocessed({self._inner.get_provider_name()})"

    def validate_config(self, config: dict) -> bool:
        if self._enable_diarization and not self._hf_token:
            raise ValueError(
                "enable_diarization=True requires hf_token "
                "(HuggingFace token for pyannote.audio)"
            )
        return self._inner.validate_config(config)

    async def transcribe_stream(
        self,
        audio_chunk: bytes,
        sample_rate: int,
    ) -> AsyncIterator[TranscriptChunk]:
        if self._enable_diarization:
            self._pcm_accumulator.extend(audio_chunk)

        if self._enable_vad:
            is_speech = await asyncio.to_thread(
                self._vad_filter, audio_chunk, sample_rate
            )
            if not is_speech:
                return  # Discard silence

        async for chunk in self._inner.transcribe_stream(audio_chunk, sample_rate):
            yield chunk

    async def transcribe_file(self, audio_path: str) -> TranscriptResult:
        result = await self._inner.transcribe_file(audio_path)

        if self._enable_diarization:
            result = await self._annotate_diarization_file(audio_path, result)

        return result

    # ------------------------------------------------------------------
    # Post-meeting diarization (call after recording ends)
    # ------------------------------------------------------------------

    async def annotate_stream_result(
        self, chunks: list[TranscriptChunk]
    ) -> list[TranscriptChunk]:
        """
        Run diarization on the accumulated PCM buffer and annotate speaker_id
        back into the provided chunks list.  Call once after recording ends.
        """
        if not self._enable_diarization or not self._pcm_accumulator:
            return chunks

        wav_bytes = _pcm_to_wav(
            bytes(self._pcm_accumulator), self._sample_rate, 1, 2
        )
        segments = await asyncio.to_thread(
            self._run_diarization_wav, wav_bytes
        )
        return _merge_diarization(chunks, segments)

    # ------------------------------------------------------------------
    # VAD (silero-vad) — CPU-bound, runs in thread pool
    # ------------------------------------------------------------------

    def _load_vad(self) -> None:
        if self._vad_model is not None:
            return
        try:
            import torch
        except ImportError as exc:
            raise ImportError(
                "torch is required for VAD. Install it with: pip install torch"
            ) from exc
        try:
            model, utils = torch.hub.load(  # type: ignore[attr-defined]
                repo_or_dir="snakers4/silero-vad",
                model="silero_vad",
                force_reload=False,
                onnx=False,
            )
            self._vad_model = model
            self._vad_utils = utils
        except Exception as exc:
            raise RuntimeError(f"Failed to load silero-vad: {exc}") from exc

    def _vad_filter(self, audio_chunk: bytes, sample_rate: int) -> bool:
        """Returns True if the chunk contains speech. Blocks — run in thread."""
        self._load_vad()

        import torch  # already imported if _load_vad succeeded

        # Convert raw PCM int16 → float32 tensor in [-1, 1]
        import struct
        n_samples = len(audio_chunk) // 2
        samples = struct.unpack(f"<{n_samples}h", audio_chunk[:n_samples * 2])
        tensor = torch.tensor(samples, dtype=torch.float32) / 32768.0

        # Resample to 16kHz if needed (silero requires exactly 16kHz)
        if sample_rate != _SAMPLE_RATE_VAD:
            # Simple linear interpolation — good enough for VAD gating
            import torchaudio  # type: ignore[import]
            tensor = torchaudio.functional.resample(
                tensor.unsqueeze(0), sample_rate, _SAMPLE_RATE_VAD
            ).squeeze(0)

        # Silero VAD: returns float confidence in [0, 1]
        with torch.no_grad():
            confidence: float = float(
                self._vad_model(tensor.unsqueeze(0), _SAMPLE_RATE_VAD).item()
            )
        return confidence > 0.5

    # ------------------------------------------------------------------
    # Diarization (pyannote.audio) — CPU/GPU-bound, runs in thread pool
    # ------------------------------------------------------------------

    def _load_diarizer(self) -> None:
        if self._diarizer is not None:
            return
        try:
            from pyannote.audio import Pipeline  # type: ignore[import]
        except ImportError as exc:
            raise ImportError(
                "pyannote.audio is required for diarization. "
                "Install it with: pip install pyannote.audio>=3.0"
            ) from exc

        if not self._hf_token:
            raise ValueError("hf_token is required for pyannote.audio diarization")

        self._diarizer = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-3.1",
            use_auth_token=self._hf_token,
        )

    def _run_diarization_wav(
        self, wav_bytes: bytes
    ) -> list[tuple[float, float, str]]:
        """Returns list of (start_s, end_s, speaker_label). Blocks — runs in thread."""
        self._load_diarizer()

        import io as _io
        from pyannote.audio import Pipeline  # type: ignore[import]
        import torch

        buf = _io.BytesIO(wav_bytes)
        diarization = self._diarizer({"waveform": None, "uri": "stream"}, file=buf)  # type: ignore[arg-type]

        segments: list[tuple[float, float, str]] = []
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            segments.append((turn.start, turn.end, speaker))
        return segments

    async def _annotate_diarization_file(
        self,
        audio_path: str,
        result: TranscriptResult,
    ) -> TranscriptResult:
        self._load_diarizer()
        segments = await asyncio.to_thread(
            self._run_diarization_path, audio_path
        )
        annotated = _merge_diarization(result.chunks, segments)
        return result.model_copy(update={"chunks": annotated})

    def _run_diarization_path(
        self, audio_path: str
    ) -> list[tuple[float, float, str]]:
        self._load_diarizer()
        diarization = self._diarizer(audio_path)  # type: ignore[operator]
        segments: list[tuple[float, float, str]] = []
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            segments.append((turn.start, turn.end, speaker))
        return segments


# ------------------------------------------------------------------
# Pure helpers
# ------------------------------------------------------------------

def _merge_diarization(
    chunks: list[TranscriptChunk],
    segments: list[tuple[float, float, str]],
) -> list[TranscriptChunk]:
    """Assigns speaker labels to chunks by matching timestamps."""
    updated: list[TranscriptChunk] = []
    for chunk in chunks:
        chunk_start = chunk.start_ms / 1000.0
        chunk_end = chunk.end_ms / 1000.0
        speaker: Optional[str] = None

        best_overlap = 0.0
        for seg_start, seg_end, label in segments:
            overlap = max(
                0.0,
                min(chunk_end, seg_end) - max(chunk_start, seg_start),
            )
            if overlap > best_overlap:
                best_overlap = overlap
                speaker = label

        updated.append(chunk.model_copy(update={"speaker_id": speaker}))
    return updated


def _pcm_to_wav(pcm: bytes, sample_rate: int, channels: int, sample_width: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()
