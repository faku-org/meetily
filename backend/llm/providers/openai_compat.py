# Dependencies:
# - httpx: Async HTTP client for POST /v1/chat/completions.
#   Handles streaming via httpx's aiter_lines() interface.
# - json: SSE line parsing for streaming responses.
# - llm.base: Shared abstract types — ChatMessage, LLMConfig, LLMResponse, ModelInfo.

from __future__ import annotations

import json
from typing import AsyncIterator, Optional

import httpx

from llm.base import (
    ChatMessage,
    LLMConfig,
    LLMProviderBase,
    LLMResponse,
    ModelInfo,
)

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_CHAT_COMPLETIONS_PATH = "/chat/completions"
_MODELS_PATH = "/models"


class OpenAIProtocolProvider(LLMProviderBase):
    """
    Handles any OpenAI-compatible /v1/chat/completions endpoint.

    Covered providers (non-exhaustive):
    - OpenAI (default base_url)
    - Ollama (http://localhost:11434/v1)
    - Groq (https://api.groq.com/openai/v1)
    - Together AI (https://api.together.xyz/v1)
    - Azure OpenAI (https://<resource>.openai.azure.com/openai/deployments/<model>)
    - LM Studio (http://localhost:1234/v1)
    - OpenRouter (https://openrouter.ai/api/v1)

    The caller is responsible for setting the correct base_url and any
    provider-specific custom_headers (e.g., Azure's api-version query param
    can be injected via a custom header proxy on the base_url itself).
    """

    def __init__(self, config: object) -> None:
        self._config = config
        base_url: str = getattr(config, "base_url", None) or _DEFAULT_BASE_URL
        self._base_url = base_url.rstrip("/")
        self._api_key: str = getattr(config, "api_key", None) or ""
        custom_headers: dict[str, str] = getattr(config, "custom_headers", {}) or {}

        headers: dict[str, str] = {
            "Content-Type": "application/json",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        headers.update(custom_headers)

        self._client = httpx.AsyncClient(headers=headers, timeout=120.0)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def close(self) -> None:
        if not self._client.is_closed:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # LLMProviderBase contract
    # ------------------------------------------------------------------

    def get_supported_models(self) -> list[ModelInfo]:
        # Static fallback — callers can also call fetch_models() for live list.
        return [
            ModelInfo("gpt-4o", "GPT-4o", context_length=128_000),
            ModelInfo("gpt-4o-mini", "GPT-4o Mini", context_length=128_000),
            ModelInfo("gpt-4-turbo", "GPT-4 Turbo", context_length=128_000),
            ModelInfo("gpt-3.5-turbo", "GPT-3.5 Turbo", context_length=16_385),
        ]

    def validate_config(self, config: dict) -> bool:
        if not config.get("model"):
            raise ValueError("openai_compat provider requires model name")
        return True

    async def complete(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> LLMResponse:
        body = _build_request_body(messages, config, stream=False)
        try:
            response = await self._client.post(
                f"{self._base_url}{_CHAT_COMPLETIONS_PATH}",
                json=body,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"OpenAI-compat API error {exc.response.status_code}: "
                f"{exc.response.text}"
            ) from exc

        data = response.json()
        choice = data["choices"][0]
        usage = data.get("usage", {})

        return LLMResponse(
            content=choice["message"]["content"],
            model=data.get("model", config.model),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            stop_reason=choice.get("finish_reason"),
        )

    async def complete_stream(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> AsyncIterator[str]:
        body = _build_request_body(messages, config, stream=True)

        async with self._client.stream(
            "POST",
            f"{self._base_url}{_CHAT_COMPLETIONS_PATH}",
            json=body,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                    delta = chunk["choices"][0].get("delta", {})
                    content: Optional[str] = delta.get("content")
                    if content:
                        yield content
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue

    # ------------------------------------------------------------------
    # Optional: fetch live model list from the provider
    # ------------------------------------------------------------------

    async def fetch_models(self) -> list[ModelInfo]:
        try:
            resp = await self._client.get(f"{self._base_url}{_MODELS_PATH}")
            resp.raise_for_status()
            return [
                ModelInfo(id=m["id"], name=m["id"])
                for m in resp.json().get("data", [])
            ]
        except Exception:
            return self.get_supported_models()


def _build_request_body(
    messages: list[ChatMessage],
    config: LLMConfig,
    stream: bool,
) -> dict:
    body: dict = {
        "model": config.model,
        "messages": [m.model_dump() for m in messages],
        "max_tokens": config.max_tokens,
        "temperature": config.temperature,
        "stream": stream,
    }
    if config.system_prompt:
        # Prepend system message if the caller didn't include one
        has_system = any(m.role == "system" for m in messages)
        if not has_system:
            body["messages"].insert(0, {"role": "system", "content": config.system_prompt})
    return body
