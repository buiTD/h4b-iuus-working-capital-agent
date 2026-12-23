"""Provider adapter for OpenAI-compatible chat, DeepSeek and Anthropic Messages."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import sqlite3
from typing import Any

import httpx
from opentelemetry import trace
from psycopg import Error as PostgresError

from app.llm.budget import reserve_attempt
from app.llm.models import ModelUsage
from app.runtime_db import application_database_location

logger = logging.getLogger("h4b_wc_agent.llm")

DEFAULT_BASE_URL = "https://api.openai.com/v1"
ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
# API alias; DeepSeek currently serves it with DeepSeek-V4.1-Flash-1214 (non-thinking mode below).
# Legacy alias deepseek-v4-flash is routed to the same model.
# See api-docs.deepseek.com/quick_start/pricing.
DEEPSEEK_MODEL = "deepseek-flash"
DEEPSEEK_MAX_OUTPUT_TOKENS = 384
DEEPSEEK_MAX_PROMPT_BYTES = 12000
DEFAULT_TIMEOUT_SECONDS = 15.0
MAX_TIMEOUT_SECONDS = 25.0


class LLMNotConfiguredError(ValueError):
    """Raised when LLM credentials/model are not configured."""


class LLMTimeoutError(ValueError):
    """Raised when an LLM request exceeds the configured timeout."""


class LLMCallError(ValueError):
    """Raised when an upstream LLM HTTP/protocol failure occurs."""


class LLMCapacityError(LLMCallError):
    """Local policy or provider capacity blocked an inference attempt."""


class LLMInvalidOutputError(ValueError):
    """Raised when the LLM returns malformed or non-object JSON."""


def _budget_setting(name: str, default: int) -> int:
    try:
        return max(0, min(default, int(os.environ.get(name, str(default)))))
    except ValueError:
        return 0


class LLMClient:
    """Synchronous entry point with a wall-clock deadline for the provider request."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self._provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
        self.last_usage: ModelUsage | None = None
        key_name = "DEEPSEEK_API_KEY" if self._provider == "deepseek" else "LLM_API_KEY"
        self._api_key = (api_key if api_key is not None else os.environ.get(key_name, "")).strip()
        router_model = os.environ.get("LLM_ROUTER_MODEL", "").strip()
        default_model = DEEPSEEK_MODEL if self._provider == "deepseek" else ""
        self._model = (
            model.strip()
            if model is not None
            else router_model or os.environ.get("LLM_MODEL", "").strip() or default_model
        )
        default_url = ANTHROPIC_BASE_URL if self._provider == "anthropic" else DEFAULT_BASE_URL
        self._base_url = (
            base_url if base_url is not None else os.environ.get("LLM_BASE_URL", "").strip()
        ).rstrip("/") or default_url
        # A dedicated provider key must go only to the provider's own endpoint.
        if self._provider == "deepseek":
            self._base_url = DEEPSEEK_BASE_URL
        self._cache_key = os.environ.get("LLM_PROMPT_CACHE_KEY", "").strip()
        self._anthropic_cache = os.environ.get("LLM_ANTHROPIC_PROMPT_CACHE", "1").strip() == "1"
        raw_timeout = timeout if timeout is not None else os.environ.get("LLM_TIMEOUT_SECONDS")
        try:
            configured = float(raw_timeout) if raw_timeout is not None else DEFAULT_TIMEOUT_SECONDS
        except (TypeError, ValueError):
            configured = DEFAULT_TIMEOUT_SECONDS
        self._timeout = (
            min(configured, MAX_TIMEOUT_SECONDS)
            if math.isfinite(configured) and configured > 0
            else DEFAULT_TIMEOUT_SECONDS
        )

    @property
    def is_configured(self) -> bool:
        """True only when both API key and model are set."""
        return bool(
            self._api_key and self._model and self._provider in {"openai", "anthropic", "deepseek"}
        )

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
        self.last_usage = None
        if not self.is_configured:
            raise LLMNotConfiguredError("LLM chưa được cấu hình")
        span = trace.get_current_span()
        span.set_attribute("iuus.llm.provider", self._provider)
        try:
            content, usage = asyncio.run(self._request_content(messages))
        except (TimeoutError, httpx.TimeoutException) as exc:
            logger.warning("LLM request timed out after %.1fs", self._timeout)
            raise LLMTimeoutError(f"LLM request timed out after {self._timeout:.1f}s") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {402, 429, 503}:
                raise LLMCapacityError(f"provider_{status}") from exc
            raise LLMCallError("LLM provider request failed") from exc
        except httpx.HTTPError as exc:
            logger.warning("LLM call failed, falling back to deterministic mode")
            raise LLMCallError("LLM provider request failed") from exc
        except (LLMCapacityError, LLMInvalidOutputError):
            raise
        except (TypeError, ValueError, KeyError, IndexError) as exc:
            raise LLMInvalidOutputError("LLM provider response has no message") from exc
        self._record_usage(usage)
        try:
            parsed = json.loads(content)
        except (TypeError, json.JSONDecodeError) as exc:
            logger.warning("LLM returned invalid JSON")
            raise LLMInvalidOutputError("LLM returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise LLMInvalidOutputError("LLM response is not a JSON object")
        return parsed

    def _record_usage(self, raw_usage: Any) -> None:
        if self.last_usage is None or not isinstance(raw_usage, dict):
            return
        details = raw_usage.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        input_tokens = raw_usage.get("prompt_tokens", raw_usage.get("input_tokens"))
        cache_total = input_tokens
        if self._provider == "deepseek":
            cached = raw_usage.get("prompt_cache_hit_tokens")
        elif self._provider == "anthropic":
            cached = raw_usage.get("cache_read_input_tokens")
            created = raw_usage.get("cache_creation_input_tokens")
            parts = (input_tokens, cached, created)
            cache_total = (
                sum(parts) if all(type(part) is int and part >= 0 for part in parts) else None
            )
        for key, value in (
            ("input_tokens", input_tokens),
            ("output_tokens", raw_usage.get("completion_tokens", raw_usage.get("output_tokens"))),
            ("cached_input_tokens", cached),
            ("cache_total_input_tokens", cache_total),
        ):
            if type(value) is int and value >= 0:
                setattr(self.last_usage, key, value)
                trace.get_current_span().set_attribute(f"iuus.llm.{key}", value)

    @staticmethod
    def _reserve_deepseek(prompt_bytes: int) -> None:
        if prompt_bytes > DEEPSEEK_MAX_PROMPT_BYTES:
            raise LLMCapacityError("input_limit")
        try:
            allowed = reserve_attempt(
                application_database_location(),
                per_minute=_budget_setting("LLM_DEEPSEEK_RPM", 12),
                per_day=_budget_setting("LLM_DEEPSEEK_DAILY_CALLS", 60),
            )
        except (sqlite3.Error, PostgresError) as exc:
            raise LLMCapacityError("budget_unavailable") from exc
        if not allowed:
            raise LLMCapacityError("local_quota")

    async def _request_content(self, messages: list[dict[str, str]]) -> tuple[str, Any]:
        async with asyncio.timeout(self._timeout):
            prompt_bytes = len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
            if self._provider == "deepseek":
                await asyncio.to_thread(self._reserve_deepseek, prompt_bytes)
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                self.last_usage = ModelUsage(
                    provider=self._provider,
                    model=self._model,
                    prompt_bytes=prompt_bytes,
                    output_limit_tokens=(
                        DEEPSEEK_MAX_OUTPUT_TOKENS if self._provider == "deepseek" else None
                    ),
                )
                trace.get_current_span().set_attribute("iuus.llm.prompt_bytes", prompt_bytes)
                if self._provider == "anthropic":
                    return await self._request_anthropic(client, messages)
                body: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                }
                if self._provider == "deepseek":
                    body["thinking"] = {"type": "disabled"}
                    body["max_tokens"] = DEEPSEEK_MAX_OUTPUT_TOKENS
                elif self._cache_key:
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
                choice = payload["choices"][0]
                if (
                    self._provider == "deepseek"
                    and isinstance(choice, dict)
                    and choice.get("finish_reason") == "length"
                ):
                    self._record_usage(payload.get("usage"))
                    raise LLMInvalidOutputError("DeepSeek reply exceeded the generation limit")
                return choice["message"]["content"], payload.get("usage")

    async def _request_anthropic(
        self, client: httpx.AsyncClient, messages: list[dict[str, str]]
    ) -> tuple[str, Any]:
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
        return content, payload.get("usage")
