"""DeepSeek adapter and deterministic fallback using a mocked provider."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.llm import budget
from app.llm.client import LLMCapacityError, LLMClient


@pytest.fixture
def deepseek(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("H4B_APP_DB", str(tmp_path / "application.sqlite"))
    monkeypatch.setenv("LLM_DEEPSEEK_RPM", "1")
    monkeypatch.delenv("LLM_ROUTER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)


def test_local_quota_counts_concurrent_workers_and_both_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(tmp_path / "budget.sqlite")
    now = 100_000.0
    monkeypatch.setattr(budget.time, "time", lambda: now)
    reserve = partial(budget.reserve_attempt, path, per_minute=1, per_day=2)
    with ThreadPoolExecutor(max_workers=4) as workers:
        assert sum(workers.map(lambda _: reserve(), range(4))) == 1
    now += 60
    assert reserve()
    now += 60
    assert not reserve()
    now = 186_400
    assert reserve()


def test_key_is_optional_and_input_limit_is_checked_before_network(
    deepseek: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def deny(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"Unexpected provider call to {request.url.host}")

    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "unrelated-key")
    monkeypatch.setattr(
        "app.llm.client.httpx.AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(deny)),
    )
    assert not LLMClient().is_configured
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    with pytest.raises(LLMCapacityError, match="input_limit"):
        LLMClient().complete_json([{"role": "user", "content": "x" * 12001}])


@pytest.mark.parametrize("provider_status", [200, 402, 429, 503])
def test_stress_api_works_without_model_and_chat_degrades(
    client: TestClient,
    synthetic_db_path: Path,
    deepseek: None,
    monkeypatch: pytest.MonkeyPatch,
    provider_status: int,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    # A leftover gateway URL must never receive the provider-specific secret.
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    calls = 0

    def provider(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        assert body["model"] == "deepseek-flash"
        assert body["thinking"] == {"type": "disabled"}
        assert body["max_tokens"] == 384
        assert body["response_format"] == {"type": "json_object"}
        assert "largest_collection_id" in body["messages"][-1]["content"]
        assert "primary_repayment_id" in body["messages"][-1]["content"]
        if provider_status != 200:
            return httpx.Response(provider_status, json={"error": {"message": "test"}})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"action": "stress_test", "invoice_id": "AR-T-1", "delay_days": 14}
                            ),
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 800,
                    "completion_tokens": 40,
                    "prompt_cache_hit_tokens": 25,
                },
            },
        )

    monkeypatch.setattr(
        "app.llm.client.httpx.AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(provider)),
    )
    assert client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"}).status_code == 201
    scenario = {"invoice_id": "AR-T-1", "delay_days": 14}
    structured = client.post("/api/v1/stress-test/SME_TRADING", json=scenario)
    assert structured.status_code == 200
    assert calls == 0

    chat = "/api/v1/advisory/SME_TRADING/chat"
    payload = {"message": "Thử hóa đơn AR-T-1 chậm 14 ngày"}
    first = client.post(chat, json=payload).json()
    assert first["llm_used"] == (provider_status == 200)
    assert first["stress_result"] == structured.json()
    usage = first["model_usage"]
    assert usage["model"] == "deepseek-flash"
    assert usage["prompt_bytes"] > 0
    assert usage["candidate_count"] >= 1
    assert usage["input_tokens"] == (800 if provider_status == 200 else None)
    assert usage["output_tokens"] == (40 if provider_status == 200 else None)
    assert usage["cached_input_tokens"] == (25 if provider_status == 200 else None)
    traces = client.get("/api/v1/advisory/SME_TRADING/traces").json()
    assert traces[0]["model_usage"] == usage
    if provider_status != 200:
        assert first["fallback_reason"] == "provider_error"
        assert first["manual_fallback"]["endpoint"] == "/api/v1/stress-test/SME_TRADING"
    second = client.post(chat, json=payload).json()
    assert not second["llm_used"]
    assert second["model_usage"] is None
    assert second["stress_result"] == structured.json()
    assert "hạn mức" in second["manual_fallback"]["reason"]
    assert calls == 1
