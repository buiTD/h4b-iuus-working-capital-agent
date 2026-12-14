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


class LLMClient:
    """Thin async-free wrapper around an OpenAI-compatible /chat/completions API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = (
            api_key if api_key is not None else os.environ.get("LLM_API_KEY", "")
        ).strip()
        self._model = (model if model is not None else os.environ.get("LLM_MODEL", "")).strip()
        self._base_url = (
            base_url if base_url is not None else os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL)
        ).rstrip("/")
        self._timeout = timeout

    @property
    def is_configured(self) -> bool:
        """True only when both API key and model are set."""
        return bool(self._api_key and self._model)

    def complete_json(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        """Call the chat API and parse the assistant message as JSON.

        Raises ValueError on network/API failure or invalid JSON so callers can
        fall back to the deterministic path.
        """
        if not self.is_configured:
            raise ValueError("LLM chưa được cấu hình (thiếu LLM_API_KEY/LLM_MODEL)")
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
            parsed = json.loads(content)
        except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
            logger.warning("LLM call failed, falling back to deterministic mode: %s", exc)
            raise ValueError(f"LLM call failed: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("LLM response is not a JSON object")
        return parsed
