"""Provider-agnostic LLM client (OpenAI-compatible chat completions)."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import httpx

logger = logging.getLogger("h4b_wc_agent.llm")

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_TIMEOUT_SECONDS = 30.0


class LLMNotConfiguredError(ValueError):
    """Raised when LLM credentials/model are not configured."""


class LLMTimeoutError(ValueError):
    """Raised when an LLM request exceeds the configured timeout."""


class LLMCallError(ValueError):
    """Raised when an upstream LLM HTTP/protocol failure occurs."""


class LLMInvalidOutputError(ValueError):
    """Raised when the LLM returns malformed or non-object JSON."""


class LLMClient:
    """Thin async-free wrapper around an OpenAI-compatible /chat/completions API."""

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
        self._model = (model if model is not None else os.environ.get("LLM_MODEL", "")).strip()
        self._base_url = (
            base_url if base_url is not None else os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL)
        ).rstrip("/")
        if timeout is not None:
            self._timeout = float(timeout)
        else:
            raw_timeout = os.environ.get("LLM_TIMEOUT_SECONDS", "").strip()
            self._timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_SECONDS

    @property
    def is_configured(self) -> bool:
        """True only when both API key and model are set."""
        return bool(self._api_key and self._model)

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
            response = httpx.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model,
                    "messages": messages,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        except httpx.TimeoutException as exc:
            logger.warning("LLM request timed out after %.1fs: %s", self._timeout, exc)
            raise LLMTimeoutError(f"LLM request timed out after {self._timeout:.1f}s") from exc
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            logger.warning("LLM call failed, falling back to deterministic mode: %s", exc)
            raise LLMCallError(f"LLM call failed: {exc}") from exc
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            logger.warning("LLM returned invalid JSON: %s", exc)
            raise LLMInvalidOutputError(f"LLM returned invalid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise LLMInvalidOutputError("LLM response is not a JSON object")
        return parsed
