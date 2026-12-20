"""Integration checks for the agent's retrieval, telemetry and tool boundaries."""

from __future__ import annotations

import asyncio
import json
import sys
from functools import partial
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.llm.client import LLMClient
from app.llm.knowledge import retrieve_policies
from app.security.consent import ConsentStore


def test_reviewed_policy_excerpts_and_compound_request(
    client: TestClient, synthetic_db_path: Path
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    assert not retrieve_policies("Xin chào!")
    assert [r.id for r in retrieve_policies("Quyền truy cập là gì?")] == ["consent"]
    url = "/api/v1/advisory/SME_TRADING/chat"
    assert client.post(url, json={"message": "Quyền truy cập là gì?"}).status_code == 403
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})

    reply = client.post(
        url,
        json={"message": "Nếu AR-T-1 chậm 7 ngày, hãy giải thích nguyên nhân thiếu tiền."},
    )
    assert reply.status_code == 200
    data = reply.json()
    assert data["stress_result"]["scenario"]["delay_days"] == 7
    assert data["diagnosis"]
    assert data["tool_runs"] == [
        "cashflow_analysis",
        "policy_lookup",
        "classify_request",
        "stress_test",
        "diagnosis",
    ]
    assert {reference["id"] for reference in data["references"]} == {"cashflow", "stress"}


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_provider_uses_stable_prefix_and_records_cache_usage(
    monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    from opentelemetry import trace

    sdk = pytest.importorskip("opentelemetry.sdk.trace")
    exporter_module = pytest.importorskip("opentelemetry.sdk.trace.export.in_memory_span_exporter")
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_ROUTER_MODEL", "router-test-model")
    monkeypatch.setenv("LLM_PROMPT_CACHE_KEY", "iuus-routing-v1")
    monkeypatch.setenv("LLM_ANTHROPIC_PROMPT_CACHE", "1")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    fixture_reply = '{"action":"explain","invoice_id":null,"delay_days":null}'
    messages = [
        {"role": "system", "content": "Stable instructions"},
        {"role": "user", "content": "Stable example question"},
        {"role": "assistant", "content": fixture_reply},
        {"role": "user", "content": "Current question"},
    ]

    def provider_stub(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "router-test-model"
        assert payload["messages"][-1] == messages[-1]
        if provider == "anthropic":
            assert request.url.path == "/v1/messages"
            assert payload["system"] == "Stable instructions"
            assert payload["messages"][-2]["content"][0]["cache_control"]["type"] == "ephemeral"
            return httpx.Response(
                200,
                json={
                    "content": [{"type": "text", "text": fixture_reply}],
                    "usage": {"cache_read_input_tokens": 512},
                },
            )
        assert request.url.path == "/v1/chat/completions"
        assert payload["prompt_cache_key"] == "iuus-routing-v1"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": fixture_reply}}],
                "usage": {"prompt_tokens_details": {"cached_tokens": 512}},
            },
        )

    monkeypatch.setattr(
        "app.llm.client.httpx.AsyncClient",
        partial(httpx.AsyncClient, transport=httpx.MockTransport(provider_stub)),
    )
    exporter = exporter_module.InMemorySpanExporter()
    tracer_provider = sdk.TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    span = tracer_provider.get_tracer(__name__).start_span("classify-test")
    with trace.use_span(span, end_on_exit=True):
        assert LLMClient(api_key="api-test-key").complete_json(messages)["action"] == "explain"
    [record] = exporter.get_finished_spans()
    assert record.attributes["iuus.llm.cached_input_tokens"] == 512
    assert record.attributes["iuus.llm.provider"] == provider
    assert "Current question" not in str(record.attributes)
    tracer_provider.shutdown()


def test_local_mcp_checks_consent_on_each_call(synthetic_db_path: Path, tmp_path: Path) -> None:
    sdk = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    _seed_full_26_weeks(synthetic_db_path)
    state_path = tmp_path / "mcp-state.sqlite"
    store = ConsentStore(state_path)
    params = sdk.StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.llm.mcp_server", "--sme-id", "SME_TRADING"],
        env={"H4B_DATA_DB": str(synthetic_db_path), "H4B_APP_DB": str(state_path)},
    )

    async def verify() -> None:
        async with stdio_client(params) as (reader, writer):
            async with sdk.ClientSession(reader, writer) as session:
                await session.initialize()
                listing = await session.list_tools()
                assert {tool.name for tool in listing.tools} == {
                    "analyze_case",
                    "diagnose_case",
                    "simulate_invoice_delay",
                    "lookup_policy",
                }
                assert all(tool.annotations.readOnlyHint for tool in listing.tools)
                assert (await session.call_tool("analyze_case", {})).isError
                store.record_consent("SME_TRADING")
                result = await session.call_tool(
                    "simulate_invoice_delay", {"invoice_id": "AR-T-1", "delay_days": 7}
                )
                assert not result.isError
                assert result.structuredContent["scenario"]["delay_days"] == 7
                store.revoke_all("SME_TRADING")
                assert (await session.call_tool("analyze_case", {})).isError
                assert not (await session.call_tool("lookup_policy", {"query": "consent"})).isError

    asyncio.run(asyncio.wait_for(verify(), timeout=20))
