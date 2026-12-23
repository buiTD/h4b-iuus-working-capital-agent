"""Rule-based chat (no LLM configured) answers common RM questions instead of 'unknown'."""

from __future__ import annotations

import pytest

from app.llm.fallback import parse_rm_question

CANDIDATES = ["AR-SME0009-0057", "AR-SME0009-0054"]


@pytest.mark.parametrize(
    "message",
    [
        "Phương án nào tốt nhất?",
        "Nên chọn sản phẩm nào?",
        "Tóm tắt khuyến nghị cho hồ sơ này",
        "Doanh nghiệp cần vay bao nhiêu?",
        "Giải thích nguồn trả nợ",
    ],
)
def test_product_and_summary_questions_are_explained(message: str) -> None:
    assert parse_rm_question(message, CANDIDATES)["action"] == "explain"


def test_stress_question_still_wins_over_explain_hints() -> None:
    parsed = parse_rm_question(
        "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?", CANDIDATES, named_ids=(CANDIDATES[0],)
    )
    assert parsed == {"action": "stress_test", "invoice_id": CANDIDATES[0], "delay_days": 14}


def test_greeting_stays_unknown() -> None:
    assert parse_rm_question("xin chào", CANDIDATES)["action"] == "unknown"
