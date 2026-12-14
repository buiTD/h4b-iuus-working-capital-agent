"""Tests for LLM guardrails, fallback parser, and the advisory chat endpoint."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.config import NON_APPROVAL_DISCLAIMER
from app.llm import fallback
from app.llm.client import LLMClient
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
                "reply": "Chạy kịch bản chậm 7 ngày.",
            }

    _seed_full_26_weeks(synthetic_db_path)
    service = AdvisoryService(synthetic_db_path, llm_client=FakeLLM())
    result = service.chat("SME_TRADING", "stress thử hóa đơn đầu tiên giúp tôi")
    assert result.llm_used is True
    assert result.action == "stress_test"
    assert result.stress_result is not None
    assert result.stress_result.scenario.delay_days == 7
