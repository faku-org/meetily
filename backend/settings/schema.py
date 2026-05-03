# Dependencies:
# - pydantic: BaseModel, Field, field_validator for validated settings models.
#   Already in requirements.txt.
# - typing: Literal, Optional for constrained type annotations.
# - pathlib: Settings file path resolution (~/.meetily/settings.json).

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------

def _meetily_settings_path() -> Path:
    return Path.home() / ".meetily" / "settings.json"


# ---------------------------------------------------------------------------
# Speech Pipeline Config
# ---------------------------------------------------------------------------

class SpeechPipelineConfig(BaseModel):
    provider: Literal["whisper_local", "deepgram", "assemblyai", "openai_whisper"] = (
        "whisper_local"
    )
    api_key: Optional[str] = None
    model_size: Optional[str] = "base"    # whisper_local only
    enable_vad: bool = False
    enable_diarization: bool = False
    hf_token: Optional[str] = None        # pyannote diarization
    language: Optional[str] = None        # None = auto-detect
    custom_options: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_diarization_deps(self) -> "SpeechPipelineConfig":
        if self.enable_diarization and not self.enable_vad:
            raise ValueError("enable_diarization requires enable_vad=True")
        if self.enable_diarization and not self.hf_token:
            raise ValueError(
                "enable_diarization=True requires hf_token "
                "(HuggingFace access token for pyannote.audio)"
            )
        cloud_providers = {"deepgram", "assemblyai", "openai_whisper"}
        if self.provider in cloud_providers and not self.api_key:
            raise ValueError(f"provider={self.provider!r} requires api_key")
        return self

    def masked(self) -> "SpeechPipelineConfig":
        """Return a copy with sensitive fields replaced by '***'."""
        data = self.model_dump()
        if data.get("api_key"):
            data["api_key"] = "***"
        if data.get("hf_token"):
            data["hf_token"] = "***"
        return SpeechPipelineConfig.model_construct(**data)


# ---------------------------------------------------------------------------
# LLM Provider Config
# ---------------------------------------------------------------------------

class LLMProviderConfig(BaseModel):
    provider: Literal["openai_compat", "anthropic"] = "openai_compat"
    base_url: Optional[str] = None       # openai_compat only; None → OpenAI default
    api_key: str = ""
    model: str = "gpt-4o-mini"
    max_tokens: int = Field(default=2048, ge=1, le=128_000)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    custom_headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def _strip_trailing_slash(cls, v: Optional[str]) -> Optional[str]:
        return v.rstrip("/") if v else v

    def masked(self) -> "LLMProviderConfig":
        data = self.model_dump()
        if data.get("api_key"):
            data["api_key"] = "***"
        return LLMProviderConfig.model_construct(**data)


# ---------------------------------------------------------------------------
# Root settings file schema
# ---------------------------------------------------------------------------

class AppSettings(BaseModel):
    speech: SpeechPipelineConfig = Field(default_factory=SpeechPipelineConfig)
    llm: LLMProviderConfig = Field(default_factory=LLMProviderConfig)


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def load_settings() -> AppSettings:
    path = _meetily_settings_path()
    if not path.exists():
        return AppSettings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return AppSettings.model_validate(raw)
    except Exception:
        # Corrupt or outdated file — fall back to defaults
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    path = _meetily_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # TODO: replace with cryptography.fernet + keyring for production key storage
    path.write_text(
        settings.model_dump_json(indent=2),
        encoding="utf-8",
    )
