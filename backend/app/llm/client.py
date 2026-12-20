"""Provider adapter for OpenAI-compatible chat and Anthropic Messages."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
from typing import Any

import httpx
from opentelemetry import trace

logger = logging.getLogger("h4b_wc_agent.llm")

DEFAULT_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
DEFAULT_TIMEOUT_SECONDS = 10.0


class LLMNotConfiguredError(ValueError):
    """Raised when LLM credentials/model are not configured."""


class LLMTimeoutError(ValueError):
    """Raised when an LLM request exceeds the configured timeout."""


class LLMCallError(ValueError):
    """Raised when an upstream LLM HTTP/protocol failure occurs."""


class LLMInvalidOutputError(ValueError):
    """Raised when the LLM returns malformed or non-object JSON."""


class LLMClient:
    """Synchronous entry point with a wall-clock deadline for the provider request."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        ).strip()
        self._provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
        router_model = os.environ.get("LLM_ROUTER_MODEL", "").strip()
        self._model = (
            model if model is not None else router_model or os.environ.get("LLM_MODEL", "")
        ).strip()
        default_url = ANTHROPIC_BASE_URL if self._provider == "anthropic" else DEFAULT_BASE_URL
        self._base_url = (
            base_url if base_url is not None else os.environ.get("LLM_BASE_URL", "").strip()
        ).rstrip("/") or default_url
        self._cache_key = os.environ.get("LLM_PROMPT_CACHE_KEY", "").strip()
        self._anthropic_cache = os.environ.get("LLM_ANTHROPIC_PROMPT_CACHE", "1").strip() == "1"
        raw_timeout = timeout if timeout is not None else os.environ.get("LLM_TIMEOUT_SECONDS")
        try:
            configured = float(raw_timeout) if raw_timeout is not None else DEFAULT_TIMEOUT_SECONDS
        except (TypeError, ValueError):
            configured = DEFAULT_TIMEOUT_SECONDS
        self._timeout = (
            min(configured, DEFAULT_TIMEOUT_SECONDS)
            if math.isfinite(configured) and configured > 0
            else DEFAULT_TIMEOUT_SECONDS
        )

    @property
    def is_configured(self) -> bool:
        """True only when both API key and model are set."""
        return bool(self._api_key and self._model and self._provider in {"openai", "anthropic"})

    @property
    def model_name(self) -> str:
        """Configured model identifier (empty when unconfigured)."""
        return self._model

    @property
    def timeout_seconds(self) -> float:
        """Configured request timeout in seconds."""
        return self._timeout

    def complete_json(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        """Call the chat API and parse the assistant message as JSON.

        Raises ValueError subclasses on unconfigured client, timeout, HTTP failure,
        or invalid JSON so callers can trace the failure and fall back cleanly.
        """
        if not self.is_configured:
            raise LLMNotConfiguredError("LLM chưa được cấu hình (thiếu LLM_API_KEY/LLM_MODEL)")
        try:
            content, cached_input_tokens = asyncio.run(self._request_content(messages))
        except (TimeoutError, httpx.TimeoutException) as exc:
            logger.warning("LLM request timed out after %.1fs", self._timeout)
            raise LLMTimeoutError(f"LLM request timed out after {self._timeout:.1f}s") from exc
        except httpx.HTTPError as exc:
            logger.warning("LLM call failed, falling back to deterministic mode")
            raise LLMCallError("LLM provider request failed") from exc
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            raise LLMInvalidOutputError("LLM provider response has no message") from exc
        try:
            parsed = json.loads(content)
        except (TypeError, json.JSONDecodeError) as exc:
            logger.warning("LLM returned invalid JSON")
            raise LLMInvalidOutputError("LLM returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise LLMInvalidOutputError("LLM response is not a JSON object")
        span = trace.get_current_span()
        span.set_attribute("iuus.llm.provider", self._provider)
        if type(cached_input_tokens) is int and cached_input_tokens >= 0:
            span.set_attribute("iuus.llm.cached_input_tokens", cached_input_tokens)
        return parsed

    async def _request_content(self, messages: list[dict[str, str]]) -> tuple[str, int | None]:
        async with asyncio.timeout(self._timeout):
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                if self._provider == "anthropic":
                    return await self._request_anthropic(client, messages)
                body: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                }
                if self._cache_key:
                    body["prompt_cache_key"] = self._cache_key
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=body,
                )
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise LLMInvalidOutputError("LLM provider response is not an object")
                usage = payload.get("usage")
                details = usage.get("prompt_tokens_details") if isinstance(usage, dict) else None
                cached_tokens = details.get("cached_tokens") if isinstance(details, dict) else None
                return payload["choices"][0]["message"]["content"], cached_tokens

    async def _request_anthropic(
        self, client: httpx.AsyncClient, messages: list[dict[str, str]]
    ) -> tuple[str, int | None]:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        conversation = [m.copy() for m in messages if m["role"] != "system"]
        # The last message contains the case question; cache only the stable examples before it.
        formatted: list[dict[str, Any]] = list(conversation)
        if self._anthropic_cache and len(conversation) > 1:
            example = conversation[-2]
            formatted[-2] = {
                "role": example["role"],
                "content": [
                    {
                        "type": "text",
                        "text": example["content"],
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            }
        response = await client.post(
            f"{self._base_url}/messages",
            headers={"x-api-key": self._api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": self._model,
                "system": system,
                "messages": formatted,
                "max_tokens": 384,
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise LLMInvalidOutputError("Anthropic response is not an object")
        content = "".join(
            block["text"]
            for block in payload["content"]
            if isinstance(block, dict) and block.get("type") == "text"
        )
        usage = payload.get("usage")
        cached_tokens = usage.get("cache_read_input_tokens") if isinstance(usage, dict) else None
        return content, cached_tokens
