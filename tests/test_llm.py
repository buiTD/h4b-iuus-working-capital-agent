"""Tests for LLM guardrails, fallback parser, and the advisory chat endpoint."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.cashflow.models import RepaymentSource
from app.config import NON_APPROVAL_DISCLAIMER
from app.llm import fallback
from app.llm.client import LLMClient, LLMTimeoutError
from app.llm.guardrails import (
    contains_banned_phrase,
    mark_untrusted,
    mask_pii_for_prompt,
    sanitize_output,
    validate_scenario_payload,
)
from app.llm.service import AdvisoryService


def test_guardrails_block_approval_implying_language() -> None:
    assert contains_banned_phrase("Khoản vay của anh đã duyệt rồi") == "đã duyệt"
    assert contains_banned_phrase("Ngân hàng chắc chắn giải ngân") == "chắc chắn giải ngân"
    assert contains_banned_phrase("Phương án tham khảo cho RM cân nhắc") is None

    cleaned = sanitize_output("Khoản vay đã duyệt.", NON_APPROVAL_DISCLAIMER)
    assert "bị bộ lọc an toàn chặn" in cleaned
    assert NON_APPROVAL_DISCLAIMER in cleaned


def test_guardrails_mask_pii_and_mark_untrusted() -> None:
    masked = mask_pii_for_prompt("MST SYN0000101 chuyển từ TK 880010101")
    assert "SYN0000101" not in masked
    assert "880010101" not in masked
    wrapped = mark_untrusted("ghi chú khách hàng")
    assert "DỮ LIỆU KHÔNG TIN CẬY" in wrapped


def test_validate_scenario_payload_rejects_foreign_invoice() -> None:
    with pytest.raises(ValueError, match="không thuộc hồ sơ"):
        validate_scenario_payload({"invoice_id": "AR-OTHER", "delay_days": 7}, {"AR-T-1", "AR-T-2"})
    with pytest.raises(ValueError, match="1 đến 28"):
        validate_scenario_payload({"invoice_id": "AR-T-1", "delay_days": 45}, {"AR-T-1"})
    assert validate_scenario_payload({"invoice_id": "AR-T-1", "delay_days": 14}, {"AR-T-1"}) == (
        "AR-T-1",
        14,
    )


def test_fallback_parser_routes_rm_questions() -> None:
    candidates = ["AR-T-1", "AR-T-2"]
    assert fallback.parse_rm_question("Nếu hóa đơn AR-T-1 chậm 14 ngày?", candidates) == {
        "action": "stress_test",
        "invoice_id": "AR-T-1",
        "delay_days": 14,
    }
    parsed = fallback.parse_rm_question("Vì sao thiếu tiền?", candidates)
    assert parsed["action"] == "explain"
    parsed = fallback.parse_rm_question("Có cách giảm vay không?", candidates)
    assert parsed["action"] == "optimize"
    parsed = fallback.parse_rm_question("Xin chào", candidates)
    assert parsed["action"] == "unknown"


def test_llm_client_not_configured_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    client = LLMClient(api_key="", model="")
    assert client.is_configured is False
    with pytest.raises(ValueError, match="chưa được cấu hình"):
        client.complete_json([{"role": "user", "content": "hi"}])


def test_llm_provider_has_a_wall_clock_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowProvider:
        def __init__(self, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> SlowProvider:
            return self

        async def __aexit__(self, *args: object) -> None:
            pass

        async def post(self, *args: object, **kwargs: object) -> None:
            await asyncio.sleep(1)
            pytest.fail("The provider request should have been cancelled")

    monkeypatch.setattr("app.llm.client.httpx.AsyncClient", SlowProvider)
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert LLMClient().timeout_seconds == 15
    assert LLMClient(timeout=30).timeout_seconds == 25
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "22")
    assert LLMClient().timeout_seconds == 22
    with pytest.raises(LLMTimeoutError):
        LLMClient(api_key="fake", model="fake", timeout=0.01).complete_json([])


@pytest.mark.parametrize(
    ("description", "matched"),
    [
        ("khoản thu lớn nhất", ["AR-T-1", "AR-T-2"]),
        ("nguồn thu chính", ["AR-T-1", "AR-T-3"]),
    ],
)
def test_repayment_ties_require_rm_confirmation(
    synthetic_db_path: Path, monkeypatch: pytest.MonkeyPatch, description: str, matched: list[str]
) -> None:
    candidates = [
        RepaymentSource(
            record_id=f"AR-T-{number}",
            kind="accounts_receivable",
            expected_date=f"2026-12-0{number}",
            amount_vnd=amount,
        )
        for number, amount in enumerate((10_000_000, 10_000_000, 5_000_000), start=1)
    ]
    analysis = SimpleNamespace(
        stress_candidates=candidates,
        top_option=SimpleNamespace(repayment_sources=[candidates[0], candidates[2]]),
    )
    monkeypatch.setattr("app.llm.tools.CaseTools.analyze", lambda *_: analysis)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    model = LLMClient(api_key="test", model="test")

    def must_not_call(*_args):
        pytest.fail("An ambiguous invoice must be confirmed before the model or stress calculation")

    monkeypatch.setattr(model, "complete_json", must_not_call)
    monkeypatch.setattr("app.llm.tools.CaseTools.stress", must_not_call)
    response = AdvisoryService(synthetic_db_path, llm_client=model).chat(
        "SME_TRADING", f"Nếu {description} về chậm 14 ngày thì sao?"
    )
    assert response.action == "clarify"
    assert response.stress_result is None and response.fallback_reason is None
    assert response.clarification is not None
    assert response.clarification.invoice_id is None
    assert response.clarification.delay_days == 14
    assert response.clarification.candidate_invoice_ids == matched
    assert [item.invoice_id for item in response.clarification.invoice_choices] == matched
    assert response.clarification.invoice_choices[0].amount_vnd == 10_000_000


def test_advisory_chat_fallback_stress_test(client: TestClient, synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_TRADING", "scopes": ["core_banking", "cic", "e_invoice"]},
    )

    r = client.post(
        "/api/v1/advisory/SME_TRADING/chat",
        json={"message": "Thử xem hóa đơn AR-T-1 chậm 14 ngày thì sao"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["action"] == "stress_test"
    assert body["llm_used"] is False
    assert body["fallback_reason"] == "not_configured"
    assert client.get("/api/v1/advisory/status").json() == {"llm_configured": False}
    assert body["stress_result"]["scenario"]["invoice_id"] == "AR-T-1"
    assert NON_APPROVAL_DISCLAIMER in body["reply"]

    r2 = client.post("/api/v1/advisory/SME_TRADING/chat", json={"message": "Vì sao thiếu tiền?"})
    assert r2.json()["action"] == "explain"

    r3 = client.post(
        "/api/v1/advisory/SME_TRADING/chat",
        json={"message": "Hóa đơn AR-OTHER-1 chậm 7 ngày"},
    )
    assert r3.status_code == 422


def test_advisory_service_uses_llm_parse_result(synthetic_db_path: Path) -> None:
    """A configured LLM returning valid JSON drives the stress-test tool call."""

    class FakeLLM(LLMClient):
        def __init__(self) -> None:
            super().__init__(api_key="k", model="m")

        def complete_json(self, messages: list[dict[str, str]]) -> dict:
            return {
                "action": "stress_test",
                "invoice_id": "AR-T-1",
                "delay_days": 7,
                "reply": "Số tiền tự bịa 987654321.",
            }

    _seed_full_26_weeks(synthetic_db_path)
    service = AdvisoryService(synthetic_db_path, llm_client=FakeLLM())
    result = service.chat("SME_TRADING", "Stress hóa đơn đầu tiên chậm một tuần")
    assert result.llm_used is True
    assert result.fallback_reason is None
    assert result.action == "stress_test"
    assert result.stress_result is not None
    assert result.stress_result.scenario.delay_days == 7
    assert "987654321" not in result.reply


@pytest.mark.parametrize(
    ("duration", "days"),
    [
        ("một tuần", 7),
        ("hai tuần", 14),
        ("ba tuần", 21),
        ("nửa tháng", 15),
        ("2 tuần", 14),
        ("14 ngày", 14),
        ("mười bốn ngày", 14),
    ],
)
def test_fallback_requires_invoice_when_the_request_is_ambiguous(duration: str, days: int) -> None:
    plan = fallback.parse_rm_question(
        f"Nếu khách hàng trả chậm {duration} thì sao?", ["AR-T-1", "AR-T-2"]
    )
    assert plan == {"action": "clarify", "invoice_id": None, "delay_days": days}


def test_chat_context_and_optimization_are_bound_to_the_current_case(
    client: TestClient,
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})
    url = "/api/v1/advisory/SME_TRADING/chat"
    context = {"sme_id": "SME_TRADING", "invoice_id": "AR-T-1", "delay_days": 14}
    reply = client.post(url, json={"message": "Nếu tăng lên 21 ngày thì sao?", "context": context})
    assert reply.status_code == 200
    assert reply.json()["stress_result"]["scenario"]["invoice_id"] == "AR-T-1"
    assert reply.json()["stress_result"]["scenario"]["delay_days"] == 21

    wrong = client.post(
        url,
        json={"message": "Nếu tăng lên 21 ngày?", "context": dict(context, sme_id="SME_HKD")},
    )
    assert wrong.status_code == 422

    simulated = client.post(
        url,
        json={"message": "Mô phỏng thu sớm hóa đơn AR-T-2 chiết khấu 2%"},
    )
    assert simulated.status_code == 200
    assert simulated.json()["optimization"]["delta_vnd"] == 4_000_000
    assert "non_credit_simulation" in simulated.json()["tool_runs"]


def test_model_cannot_supply_missing_user_scenario_parameters(synthetic_db_path: Path) -> None:
    class InventedScenario(LLMClient):
        def complete_json(self, messages: list[dict[str, str]]) -> dict:
            return {"action": "stress_test", "invoice_id": "AR-T-1", "delay_days": 7}

    _seed_full_26_weeks(synthetic_db_path)
    service = AdvisoryService(
        synthetic_db_path,
        llm_client=InventedScenario(api_key="fake", model="fake"),
    )
    answer = service.chat("SME_TRADING", "Nếu khách hàng chậm hai tuần thì sao?")
    assert answer.action == "clarify"
    assert answer.clarification and answer.clarification.delay_days == 14
    assert answer.stress_result is None
    assert answer.fallback_reason == "scenario_mismatch"


def test_advisory_chat_masks_pii_in_prompt_and_persists_trace(
    synthetic_db_path: Path, tmp_path: Path
) -> None:
    """RM messages containing MST/account numbers are masked before LLM and in traces."""
    from app.llm.prompts import SYSTEM_PROMPT
    from app.llm.trace_store import ScenarioTraceStore

    captured_messages: list[dict[str, str]] = []

    class CapturingLLM(LLMClient):
        def __init__(self) -> None:
            super().__init__(api_key="k", model="m")

        def complete_json(self, messages: list[dict[str, str]]) -> dict:
            captured_messages.extend(messages)
            return {
                "action": "stress_test",
                "invoice_id": "AR-T-1",
                "delay_days": 14,
                "reply": "Đã chạy kịch bản.",
            }

    _seed_full_26_weeks(synthetic_db_path)
    trace_store = ScenarioTraceStore(tmp_path / "traces.sqlite")
    service = AdvisoryService(synthetic_db_path, llm_client=CapturingLLM(), trace_store=trace_store)

    res = service.chat(
        "SME_TRADING",
        "Khách MST SYN0000101 STK 880000101 hóa đơn AR-T-1 chậm 14 ngày",
    )
    assert res.trace_id is not None
    assert res.trace_mode == "llm"
    assert res.trace_status == "success"
    user_msg = captured_messages[-1]["content"]
    assert "SYN0000101" not in user_msg
    assert "880000101" not in user_msg
    assert SYSTEM_PROMPT in captured_messages[0]["content"]

    traces = trace_store.list_for_sme("SME_TRADING")
    assert len(traces) == 1
    assert "SYN0000101" not in traces[0].question_masked
    assert "880000101" not in traces[0].question_masked
    assert traces[0].parsed_invoice_id == "AR-T-1"
    assert traces[0].parsed_delay_days == 14
    assert trace_store.list_for_sme("SME_OTHER") == []


def test_advisory_chat_timeout_records_trace_and_manual_fallback(
    synthetic_db_path: Path, tmp_path: Path
) -> None:
    """Timeout yields timeout_fallback trace, timed_out=True, and actionable manual_fallback."""
    from app.llm.client import LLMTimeoutError
    from app.llm.trace_store import ScenarioTraceStore

    class TimeoutLLM(LLMClient):
        def __init__(self) -> None:
            super().__init__(api_key="k", model="gpt-test", timeout=5.0)

        def complete_json(self, messages: list[dict[str, str]]) -> dict:
            raise LLMTimeoutError("LLM request timed out after 5.0s")

    _seed_full_26_weeks(synthetic_db_path)
    trace_store = ScenarioTraceStore(tmp_path / "traces.sqlite")
    service = AdvisoryService(synthetic_db_path, llm_client=TimeoutLLM(), trace_store=trace_store)

    res = service.chat("SME_TRADING", "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?")
    assert res.llm_used is False
    assert res.timed_out is True
    assert res.trace_mode == "timeout_fallback"
    assert res.trace_status == "timeout"
    assert res.fallback_reason == "timeout"
    assert res.manual_fallback is not None
    assert res.manual_fallback.suggested_invoice_id == "AR-T-1"
    assert res.stress_result is not None
    assert res.stress_result.scenario.invoice_id == "AR-T-1"

    traces = trace_store.list_for_sme("SME_TRADING")
    assert len(traces) == 1
    assert traces[0].mode == "timeout_fallback"
    assert traces[0].status == "timeout"


def test_advisory_chat_invalid_json_and_foreign_id_traces(
    synthetic_db_path: Path, tmp_path: Path
) -> None:
    """Invalid LLM JSON falls back safely; explicit foreign invoice ID fails 422 & logs trace."""
    from fastapi.testclient import TestClient

    from app.llm.client import LLMInvalidOutputError
    from app.llm.trace_store import ScenarioTraceStore
    from app.main import create_app

    class BrokenLLM(LLMClient):
        def __init__(self) -> None:
            super().__init__(api_key="k", model="gpt-broken")

        def complete_json(self, messages: list[dict[str, str]]) -> dict:
            raise LLMInvalidOutputError("bad json")

    _seed_full_26_weeks(synthetic_db_path)
    trace_store = ScenarioTraceStore(tmp_path / "traces.sqlite")
    svc = AdvisoryService(synthetic_db_path, llm_client=BrokenLLM(), trace_store=trace_store)
    ok = svc.chat("SME_TRADING", "Nếu nguồn trả nợ chính chậm 10 ngày?")
    assert ok.trace_mode == "error_fallback"
    assert ok.trace_status == "invalid_output"
    assert ok.fallback_reason == "invalid_output"
    assert ok.manual_fallback is not None
    assert ok.stress_result is not None

    app = create_app(db_path=synthetic_db_path, trace_store=trace_store)
    client = TestClient(app)
    client.post(
        "/api/v1/consent",
        json={
            "sme_id": "SME_TRADING",
            "scopes": ["cic", "core_banking", "e_invoice"],
            "granted_by": "RM01",
        },
    )
    bad = client.post(
        "/api/v1/advisory/SME_TRADING/chat",
        json={"message": "Hóa đơn AR-OTHER-1 chậm 7 ngày"},
    )
    assert bad.status_code == 422

    bad_days = client.post(
        "/api/v1/advisory/SME_TRADING/chat",
        json={"message": "Hóa đơn AR-T-1 chậm 45 ngày"},
    )
    assert bad_days.status_code == 422

    sugg = client.get("/api/v1/advisory/SME_TRADING/suggested-scenarios")
    assert sugg.status_code == 200
    assert len(sugg.json()) >= 1
    assert sugg.json()[0]["invoice_id"] == "AR-T-1"

    tr = client.get("/api/v1/advisory/SME_TRADING/traces")
    assert tr.status_code == 200
    modes = [row["mode"] for row in tr.json()]
    assert "rejected" in modes


def test_prompt_engineering_doc_matches_code() -> None:
    """Deliverable D8 stays 100% verbatim in sync with backend/app/llm/."""
    from app.llm.guardrails import BANNED_PHRASES
    from app.llm.prompts import FEW_SHOT_EXAMPLES, SYSTEM_PROMPT

    doc_path = Path(__file__).resolve().parents[1] / "docs" / "prompt-engineering.md"
    doc_text = doc_path.read_text(encoding="utf-8")
    assert SYSTEM_PROMPT.strip() in doc_text
    for shot in FEW_SHOT_EXAMPLES:
        assert shot["user"] in doc_text
        assert shot["assistant"] in doc_text
    for phrase in BANNED_PHRASES:
        assert phrase in doc_text
