"""Deterministic fallback: parse RM questions and narrate engine results without an LLM."""

from __future__ import annotations

from typing import Any

from app.cashflow.models import CaseCashflowAnalysis
from app.diagnosis.models import DiagnosisReport
from app.llm.guardrails import (
    extract_explicit_invoice_token,
    extract_raw_delay_days_from_text,
    parse_delay_days_from_text,
)
from app.llm.models import SuggestedScenario
from app.stress.models import StressTestResponse

_STRESS_HINTS = ("chậm", "cham", "trễ", "tre", "delay", "stress", "nếu về muộn", "về muộn")
_SEMANTIC_CANDIDATE_HINTS = (
    "lớn nhất",
    "lon nhat",
    "nguồn trả",
    "nguon tra",
    "nguồn thu",
    "nguon thu",
    "hóa đơn đầu",
    "hoa don",
    "khoản thu",
    "khoan thu",
    "chính",
)
_EXPLAIN_HINTS = ("vì sao", "tại sao", "nguyên nhân", "giải thích", "why")
_OPTIMIZE_HINTS = ("giảm vay", "không vay", "phi tín dụng", "tối ưu", "thu sớm", "dãn nợ")


def parse_rm_question(
    message: str,
    candidate_invoice_ids: list[str],
    preferred_invoice_id: str | None = None,
) -> dict[str, Any]:
    """Map a free-text RM question to a structured action without any LLM call."""
    text = message.strip()
    lowered = text.lower()

    invoice_id = next((cid for cid in candidate_invoice_ids if cid.lower() in lowered), None)
    if invoice_id is None:
        explicit_token = extract_explicit_invoice_token(text)
        if explicit_token is not None:
            invoice_id = explicit_token
        elif (
            candidate_invoice_ids
            and (
                any(hint in lowered for hint in _SEMANTIC_CANDIDATE_HINTS)
                or any(hint in lowered for hint in _STRESS_HINTS)
            )
            and (
                extract_raw_delay_days_from_text(text) is not None
                or any(hint in lowered for hint in _STRESS_HINTS)
            )
        ):
            invoice_id = (
                preferred_invoice_id
                if preferred_invoice_id in candidate_invoice_ids
                else candidate_invoice_ids[0]
            )

    delay_days = parse_delay_days_from_text(text)
    raw_delay_days = extract_raw_delay_days_from_text(text)
    effective_days = (
        raw_delay_days if (raw_delay_days is not None and delay_days is None) else (delay_days or 7)
    )
    if invoice_id and raw_delay_days is not None:
        return {"action": "stress_test", "invoice_id": invoice_id, "delay_days": effective_days}
    if any(hint in lowered for hint in _STRESS_HINTS) and (
        invoice_id or raw_delay_days is not None
    ):
        return {"action": "stress_test", "invoice_id": invoice_id, "delay_days": effective_days}
    if any(hint in lowered for hint in _OPTIMIZE_HINTS):
        return {"action": "optimize", "invoice_id": None, "delay_days": None}
    if any(hint in lowered for hint in _EXPLAIN_HINTS):
        return {"action": "explain", "invoice_id": None, "delay_days": None}
    return {"action": "unknown", "invoice_id": None, "delay_days": None}


def pick_preferred_candidate_id(analysis: CaseCashflowAnalysis) -> str | None:
    """Pick the top repayment source (or largest stress candidate) for semantic prompts."""
    if not analysis.stress_candidates:
        return None
    if analysis.top_option and analysis.top_option.repayment_sources:
        candidate_set = {c.record_id for c in analysis.stress_candidates}
        top_sources = sorted(
            (s for s in analysis.top_option.repayment_sources if s.record_id in candidate_set),
            key=lambda s: (-s.amount_vnd, s.expected_date, s.record_id),
        )
        if top_sources:
            return top_sources[0].record_id
    largest = max(
        analysis.stress_candidates,
        key=lambda c: (c.amount_vnd, c.record_id),
    )
    return largest.record_id


def build_suggested_scenarios(analysis: CaseCashflowAnalysis) -> list[SuggestedScenario]:
    """Build deterministic 1-click stress scenario chips from ranked candidates."""
    candidates = list(analysis.stress_candidates)
    if not candidates:
        return []
    repay_ids = (
        {s.record_id for s in analysis.top_option.repayment_sources}
        if analysis.top_option
        else set()
    )
    ordered = sorted(
        candidates,
        key=lambda c: (
            0 if c.record_id in repay_ids else 1,
            -c.amount_vnd,
            c.expected_date,
            c.record_id,
        ),
    )
    suggestions: list[SuggestedScenario] = []
    seen: set[tuple[str, int]] = set()
    presets = [
        (0, 14, "Nguồn chính chậm 14 ngày"),
        (1 if len(ordered) > 1 else 0, 21, "Kịch bản chậm 21 ngày"),
        (0, 28, "Áp lực tối đa 28 ngày"),
    ]
    for idx, days, prefix in presets:
        cand = ordered[idx]
        if (cand.record_id, days) in seen:
            continue
        seen.add((cand.record_id, days))
        suggestions.append(
            SuggestedScenario(
                label=f"{prefix} ({cand.record_id})",
                prompt=f"Nếu hóa đơn {cand.record_id} về chậm {days} ngày thì sao?",
                invoice_id=cand.record_id,
                delay_days=days,
                amount_vnd=cand.amount_vnd,
                expected_date=cand.expected_date,
            )
        )
    return suggestions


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
    """Render the before/after stress comparison, affected sources, and levers."""
    sc = result.scenario
    lines = [
        (
            f"Kịch bản: {sc.invoice_id} chậm {sc.delay_days} ngày "
            f"({sc.original_date} → {sc.revised_date})."
        ),
        (
            f"Đáy số dư trước stress: {sc.base_lowest_balance_vnd:,} VND; "
            f"sau stress: {result.stressed_analysis.forecast.lowest_balance_vnd:,} VND."
        ),
    ]
    if result.comparison is not None:
        comp = result.comparison
        lines.append(
            f"Nhu cầu vốn 26 tuần: {comp.baseline_funding_need_26w_vnd:,} VND → "
            f"{comp.stressed_funding_need_26w_vnd:,} VND "
            f"(chênh lệch {comp.funding_need_26w_delta_vnd:+,} VND); "
            f"tuần âm đầu tiên: {comp.baseline_first_negative_week or 'không'} → "
            f"{comp.stressed_first_negative_week or 'không'}."
        )
    if result.repayment_broken:
        lines.append("Kịch bản xấu làm ĐỨT nguồn trả nợ của phương án dẫn đầu.")
    elif result.risk_increased:
        lines.append("Rủi ro thanh khoản/nhu cầu vốn TĂNG dưới kịch bản chậm thu.")
    else:
        lines.append("Nguồn trả nợ vẫn an toàn dưới kịch bản xấu.")

    if result.affected_repayment_sources:
        lines.append("Nguồn trả nợ bị ảnh hưởng:")
        for src in result.affected_repayment_sources[:3]:
            lines.append(f"- {src.record_id} ({src.amount_vnd:,} VND, {src.impact}): {src.detail}")

    if result.non_credit_alternatives:
        lines.append("Phương án phi tín dụng ưu tiên (Vay ít hơn / Không vay):")
        for lever in result.non_credit_alternatives[:3]:
            lines.append(
                f"- {lever.title} ({lever.potential_amount_vnd:,} VND): {lever.description}"
            )

    for suggestion in result.adjustments:
        lines.append(f"- [{suggestion.action}] {suggestion.detail}")
    return "\n".join(lines)
