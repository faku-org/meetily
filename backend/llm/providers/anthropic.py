# Dependencies:
# - httpx: Async HTTP client for POST /v1/messages.
#   Streaming uses httpx server-sent-events via aiter_lines().
# - json: SSE payload parsing.
# - llm.base: Shared abstract types.
#
# Schema differences vs OpenAI handled natively here — no internal
# adaptation to the OpenAI schema; normalization only at LLMResponse boundary.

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

_ANTHROPIC_BASE_URL = "https://api.anthropic.com"
_MESSAGES_PATH = "/v1/messages"
_ANTHROPIC_VERSION = "2023-06-01"

# Models with their known context lengths
_KNOWN_MODELS: list[ModelInfo] = [
    ModelInfo("claude-opus-4-7-20251101", "Claude Opus 4.7", context_length=200_000),
    ModelInfo("claude-sonnet-4-6-20251001", "Claude Sonnet 4.6", context_length=200_000),
    ModelInfo("claude-haiku-4-5-20251001", "Claude Haiku 4.5", context_length=200_000),
    ModelInfo("claude-3-5-sonnet-20241022", "Claude 3.5 Sonnet", context_length=200_000),
    ModelInfo("claude-3-5-haiku-20241022", "Claude 3.5 Haiku", context_length=200_000),
    ModelInfo("claude-3-opus-20240229", "Claude 3 Opus", context_length=200_000),
]


class AnthropicProtocolProvider(LLMProviderBase):
    """
    Handles Anthropic's /v1/messages API natively.

    Key schema differences from OpenAI kept native (not adapted):
    - Request: `max_tokens` is required; `system` is a top-level field,
      not a role:system message inside `messages`.
    - Response: text is at `content[0].text`, not `choices[0].message.content`.
    - Streaming events: `content_block_delta` with `delta.text`,
      not `choices[0].delta.content`.
    - Stop reason: `end_turn` / `max_tokens` / `stop_sequence`
      (not `stop` / `length`).

    Normalization to LLMResponse happens once at the boundary.
    """

    def __init__(self, config: object) -> None:
        self._config = config
        self._api_key: str = getattr(config, "api_key", None) or ""
        custom_headers: dict[str, str] = getattr(config, "custom_headers", {}) or {}

        headers: dict[str, str] = {
            "x-api-key": self._api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        headers.update(custom_headers)

        self._client = httpx.AsyncClient(
            base_url=_ANTHROPIC_BASE_URL,
            headers=headers,
            timeout=120.0,
        )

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
        return _KNOWN_MODELS

    def validate_config(self, config: dict) -> bool:
        if not config.get("api_key"):
            raise ValueError("Anthropic provider requires api_key")
        if not config.get("model"):
            raise ValueError("Anthropic provider requires model name")
        return True

    async def complete(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> LLMResponse:
        body = _build_request_body(messages, config, stream=False)

        try:
            response = await self._client.post(_MESSAGES_PATH, json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"Anthropic API error {exc.response.status_code}: "
                f"{exc.response.text}"
            ) from exc

        # Native Anthropic response schema
        data = response.json()
        content_blocks: list[dict] = data.get("content", [])
        text = next(
            (b["text"] for b in content_blocks if b.get("type") == "text"),
            "",
        )
        usage = data.get("usage", {})

        return LLMResponse(
            content=text,
            model=data.get("model", config.model),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            stop_reason=data.get("stop_reason"),
        )

    async def complete_stream(
        self,
        messages: list[ChatMessage],
        config: LLMConfig,
    ) -> AsyncIterator[str]:
        body = _build_request_body(messages, config, stream=True)

        async with self._client.stream("POST", _MESSAGES_PATH, json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = line[6:].strip()
                if not payload:
                    continue
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    continue

                # Anthropic streaming event: content_block_delta
                if event.get("type") == "content_block_delta":
                    delta = event.get("delta", {})
                    if delta.get("type") == "text_delta":
                        text: Optional[str] = delta.get("text")
                        if text:
                            yield text


def _build_request_body(
    messages: list[ChatMessage],
    config: LLMConfig,
    stream: bool,
) -> dict:
    """
    Builds the native Anthropic request body.

    - `system` is extracted from messages and placed as a top-level field.
    - `max_tokens` is required by Anthropic (unlike OpenAI where it's optional).
    """
    system_content: Optional[str] = config.system_prompt
    user_messages: list[dict] = []

    for msg in messages:
        if msg.role == "system":
            # Anthropic's system field takes the last system message
            system_content = msg.content
        else:
            user_messages.append({"role": msg.role, "content": msg.content})

    body: dict = {
        "model": config.model,
        "max_tokens": config.max_tokens,  # required
        "temperature": config.temperature,
        "messages": user_messages,
        "stream": stream,
    }
    if system_content:
        body["system"] = system_content

    return body
