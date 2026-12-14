"""Deterministic fallback: parse RM questions and narrate engine results without an LLM."""

from __future__ import annotations

from typing import Any

from app.cashflow.models import CaseCashflowAnalysis
from app.diagnosis.models import DiagnosisReport
from app.llm.guardrails import parse_delay_days_from_text
from app.stress.models import StressTestResponse

_STRESS_HINTS = ("chậm", "cham", "trễ", "tre", "delay", "stress", "nếu về muộn", "về muộn")
_EXPLAIN_HINTS = ("vì sao", "tại sao", "nguyên nhân", "giải thích", "why")
_OPTIMIZE_HINTS = ("giảm vay", "không vay", "phi tín dụng", "tối ưu", "thu sớm", "dãn nợ")


def parse_rm_question(message: str, candidate_invoice_ids: list[str]) -> dict[str, Any]:
    """Map a free-text RM question to a structured action without any LLM call."""
    text = message.strip()
    lowered = text.lower()

    invoice_id = next((cid for cid in candidate_invoice_ids if cid.lower() in lowered), None)
    delay_days = parse_delay_days_from_text(text)
    if invoice_id and delay_days:
        return {"action": "stress_test", "invoice_id": invoice_id, "delay_days": delay_days}
    if any(hint in lowered for hint in _STRESS_HINTS) and (invoice_id or delay_days):
        return {"action": "stress_test", "invoice_id": invoice_id, "delay_days": delay_days or 7}
    if any(hint in lowered for hint in _OPTIMIZE_HINTS):
        return {"action": "optimize", "invoice_id": None, "delay_days": None}
    if any(hint in lowered for hint in _EXPLAIN_HINTS):
        return {"action": "explain", "invoice_id": None, "delay_days": None}
    return {"action": "unknown", "invoice_id": None, "delay_days": None}


def narrate_analysis(analysis: CaseCashflowAnalysis) -> str:
    """Render the deterministic analysis into a Vietnamese narrative for the RM."""
    flow = analysis.forecast
    lines = [
        f"Quyết định đề xuất: {analysis.decision}.",
        (
            f"Nhu cầu vốn 26 tuần: {flow.funding_need_26w_vnd:,} VND "
            f"(13 tuần đầu: {flow.funding_need_13w_vnd:,} VND); "
            f"mức an toàn {flow.safety_buffer_vnd:,} VND; "
            f"đáy số dư {flow.lowest_balance_vnd:,} VND tại tuần {flow.lowest_week}."
        ),
    ]
    if analysis.top_option:
        top = analysis.top_option
        sources = ", ".join(
            f"{s.record_id} ({s.amount_vnd:,} VND, {s.expected_date})"
            for s in top.repayment_sources[:3]
        )
        lines.append(
            f"Phương án dẫn đầu: {top.ma_san_pham} — {top.amount_vnd:,} VND, "
            f"chi phí ước tính {top.estimated_cost_vnd:,} VND. Nguồn trả nợ: {sources}."
        )
    if analysis.vpbank_alternative:
        alt = analysis.vpbank_alternative
        lines.append(f"Phương án VPBank gần nhất: {alt.ma_san_pham}. {alt.reason_gap}")
    if analysis.missing_credit_docs:
        lines.append("Hồ sơ còn thiếu: " + "; ".join(analysis.missing_credit_docs))
    return "\n".join(lines)


def narrate_diagnosis(report: DiagnosisReport) -> str:
    """Render diagnosis findings and non-credit levers into a narrative."""
    lines = ["Kết quả chẩn đoán nguyên nhân thiếu tiền:"]
    for finding in report.findings:
        lines.append(f"- [{finding.severity}] {finding.title}: {finding.detail}")
    if report.levers:
        lines.append("Đòn bẩy phi tín dụng đề xuất:")
        for lever in report.levers:
            lines.append(f"- {lever.title}: {lever.description}")
    return "\n".join(lines)


def narrate_stress_result(result: StressTestResponse) -> str:
    """Render the stress-test comparison into a narrative."""
    sc = result.scenario
    lines = [
        (
            f"Kịch bản: hóa đơn {sc.invoice_id} chậm {sc.delay_days} ngày "
            f"({sc.original_date} → {sc.revised_date})."
        ),
        (
            f"Đáy số dư trước stress: {sc.base_lowest_balance_vnd:,} VND; "
            f"sau stress: {result.stressed_analysis.forecast.lowest_balance_vnd:,} VND."
        ),
    ]
    if result.repayment_broken:
        lines.append("Kịch bản xấu làm ĐỨT nguồn trả nợ của phương án dẫn đầu.")
    else:
        lines.append("Nguồn trả nợ vẫn an toàn dưới kịch bản xấu.")
    for suggestion in result.adjustments:
        lines.append(f"- [{suggestion.action}] {suggestion.detail}")
    return "\n".join(lines)
