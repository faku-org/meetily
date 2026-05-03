# Dependencies:
# - abc: Standard library ABC for interface contracts
# - typing: AsyncIterator, Optional for type annotations
# - pydantic: BaseModel for validated data containers (already in requirements.txt)
# - dataclasses: Lightweight ModelInfo container

from abc import ABC, abstractmethod
from typing import Optional, AsyncIterator
from dataclasses import dataclass, field
from pydantic import BaseModel


class ChatMessage(BaseModel):
    role: str  # "system" | "user" | "assistant"
    content: str


class LLMConfig(BaseModel):
    model: str
    max_tokens: int = 2048
    temperature: float = 0.3
    system_prompt: Optional[str] = None
    custom_headers: dict[str, str] = {}


class LLMResponse(BaseModel):
    """Normalized response boundary — provider differences resolved here."""
    content: str
    model: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    stop_reason: Optional[str] = None


@dataclass
class ModelInfo:
    id: str
    name: str
    context_length: Optional[int] = None
    supports_streaming: bool = True


class LLMProviderBase(ABC):
    """
    Abstract base for all LLM protocol adapters.

    Concrete providers translate their native wire schema into the
    normalized LLMResponse at the boundary — no cross-provider leakage.
    """

    @abstractmethod
    async def complete(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> LLMResponse:
        """Single-shot completion."""
        ...

    @abstractmethod
    async def complete_stream(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> AsyncIterator[str]:
        """Streaming completion; yields text deltas."""
        ...

    @abstractmethod
    def get_supported_models(self) -> list[ModelInfo]:
        """Return known models for this provider (may be static or fetched)."""
        ...

    @abstractmethod
    def validate_config(self, config: dict) -> bool:
        """Check required fields before any network call."""
        ...

    async def close(self) -> None:
        """Release HTTP sessions or other resources. Override as needed."""

    async def __aenter__(self) -> "LLMProviderBase":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()


class LLMProviderFactory:
    """
    Instantiates the correct LLM adapter from an LLMProviderConfig.
    Imports are deferred so unused providers add no import cost.
    """

    @staticmethod
    def create(config: "LLMProviderConfig") -> LLMProviderBase:  # type: ignore[name-defined]
        match config.provider:
            case "openai_compat":
                from llm.providers.openai_compat import OpenAIProtocolProvider
                return OpenAIProtocolProvider(config)
            case "anthropic":
                from llm.providers.anthropic import AnthropicProtocolProvider
                return AnthropicProtocolProvider(config)
            case _:
                raise ValueError(f"Unknown LLM provider: {config.provider}")
