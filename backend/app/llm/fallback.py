"""Deterministic fallback: parse RM questions and narrate engine results without an LLM."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.cashflow.models import CaseCashflowAnalysis
from app.diagnosis.models import DiagnosisReport, OptimizeLeverRequest
from app.formatting import fmt_int
from app.llm.guardrails import (
    extract_invoice_tokens,
    extract_raw_delay_days_from_text,
    normalize_vietnamese,
)
from app.llm.models import AdvisoryScenarioContext, SuggestedScenario
from app.stress.models import StressTestResponse

_STRESS_HINT = re.compile(r"\b(?:cham|tre|delay|stress|ve muon)\b")
_MAIN_SOURCE_HINTS = ("nguon thu chinh", "nguon tra chinh", "nguon tra no chinh")
_EXPLAIN_HINTS = (
    "vi sao",
    "tai sao",
    "nguyen nhan",
    "giai thich",
    "why",
    "phuong an",
    "san pham",
    "tot nhat",
    "nen chon",
    "khuyen nghi",
    "nguon tra",
    "nhu cau von",
    "can vay",
    "vay bao nhieu",
    "tom tat",
)
_OPTIMIZE_HINTS = (
    "giam vay",
    "giam nhu cau vay",
    "khong vay",
    "phi tin dung",
    "toi uu",
    "thu som",
    "dan no",
    "gian no",
    "von chu",
)
_FOLLOW_UP_HINTS = ("tang len", "giam xuong", "doi sang", "doi thanh", "khoan nay", "hoa don nay")


def requests_root_cause(message: str) -> bool:
    """Recognize an explicit request for diagnosis alongside a simulation."""
    text = normalize_vietnamese(message)
    return any(hint in text for hint in ("nguyen nhan", "vi sao thieu tien", "tai sao thieu tien"))


def parse_rm_question(
    message: str,
    candidate_invoice_ids: list[str],
    preferred_invoice_id: str | None = None,
    context: AdvisoryScenarioContext | None = None,
) -> dict[str, Any]:
    """Map a free-text RM question to a structured action without any LLM call."""
    lowered = normalize_vietnamese(message)
    delay_days = extract_raw_delay_days_from_text(message)
    explicit = extract_invoice_tokens(message)
    suffix = re.search(r"\bhoa don\s+(?:so\s+)?(\d{2,6})\b", lowered)
    follow_up = context is not None and (
        any(hint in lowered for hint in _FOLLOW_UP_HINTS)
        or (context.delay_days is None and delay_days is not None)
    )
    if _STRESS_HINT.search(lowered) or (
        delay_days is not None
        and (explicit or suffix or follow_up)
        and not any(hint in lowered for hint in _OPTIMIZE_HINTS)
    ):
        by_upper = {cid.upper(): cid for cid in candidate_invoice_ids}
        invoice_id = None
        if len(explicit) == 1:
            token = next(iter(explicit))
            invoice_id = by_upper.get(token, token)
        elif suffix and not explicit:
            matches = [cid for cid in candidate_invoice_ids if cid.endswith("-" + suffix[1])]
            if len(matches) == 1:
                invoice_id = matches[0]
        elif not explicit and candidate_invoice_ids:
            if "lon nhat" in lowered or "hoa don dau" in lowered:
                invoice_id = candidate_invoice_ids[0]
            elif any(hint in lowered for hint in _MAIN_SOURCE_HINTS):
                invoice_id = preferred_invoice_id
            elif follow_up and context and context.invoice_id in candidate_invoice_ids:
                invoice_id = context.invoice_id
            elif len(candidate_invoice_ids) == 1:
                invoice_id = candidate_invoice_ids[0]
        if invoice_id is None or delay_days is None:
            return {"action": "clarify", "invoice_id": invoice_id, "delay_days": delay_days}
        return {"action": "stress_test", "invoice_id": invoice_id, "delay_days": delay_days}
    if any(hint in lowered for hint in _OPTIMIZE_HINTS):
        return {"action": "optimize", "invoice_id": None, "delay_days": None}
    if any(hint in lowered for hint in _EXPLAIN_HINTS):
        return {"action": "explain", "invoice_id": None, "delay_days": None}
    return {"action": "unknown", "invoice_id": None, "delay_days": None}


def parse_optimization_lever(message: str) -> OptimizeLeverRequest | None:
    """Parse only explicitly stated optimization inputs for a one-lever simulation."""
    lowered = normalize_vietnamese(message)
    if "thu som" in lowered:
        invoices = extract_invoice_tokens(message)
        discount = re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*%", lowered)
        if len(invoices) == 1 and (discount or "khong chiet khau" in lowered):
            rate = float(discount[1].replace(",", ".")) / 100 if discount else 0
            return OptimizeLeverRequest(
                lever="thu_som_cong_no",
                invoice_ids=sorted(invoices),
                discount_pct=rate,
            )
    if "dan no" in lowered or "gian no" in lowered:
        bills = re.findall(r"\b(?:AP|BILL)[-_][A-Z0-9_-]+\b", message.upper())
        delay_days = extract_raw_delay_days_from_text(message)
        if len(bills) == 1 and delay_days is not None:
            return OptimizeLeverRequest(lever="dan_no_ncc", bill_ids=bills, extra_days=delay_days)
    if "von chu" in lowered:
        amount = re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(trieu|ty)\b", lowered)
        if amount:
            scale = 1_000_000 if amount[2] == "trieu" else 1_000_000_000
            vnd = int(Decimal(amount[1].replace(",", ".")) * scale)
            return OptimizeLeverRequest(lever="von_chu", amount_vnd=vnd)
    return None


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
            f"Nhu cầu vốn 26 tuần: {fmt_int(flow.funding_need_26w_vnd)} VND "
            f"(13 tuần đầu: {fmt_int(flow.funding_need_13w_vnd)} VND); "
            f"mức an toàn {fmt_int(flow.safety_buffer_vnd)} VND; "
            f"đáy số dư {fmt_int(flow.lowest_balance_vnd)} VND tại tuần {flow.lowest_week}."
        ),
    ]
    if analysis.top_option:
        top = analysis.top_option
        sources = ", ".join(
            f"{s.record_id} ({fmt_int(s.amount_vnd)} VND, {s.expected_date})"
            for s in top.repayment_sources[:3]
        )
        lines.append(
            f"Phương án dẫn đầu: {top.ma_san_pham} — {fmt_int(top.amount_vnd)} VND, "
            f"chi phí ước tính {fmt_int(top.estimated_cost_vnd or 0)} VND. "
            f"Nguồn trả nợ: {sources or 'chưa xác định'}."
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
            f"Đáy số dư trước stress: {fmt_int(sc.base_lowest_balance_vnd)} VND; "
            f"sau stress: {fmt_int(result.stressed_analysis.forecast.lowest_balance_vnd)} VND."
        ),
    ]
    if result.comparison is not None:
        comp = result.comparison
        lines.append(
            f"Nhu cầu vốn 26 tuần: {fmt_int(comp.baseline_funding_need_26w_vnd)} VND → "
            f"{fmt_int(comp.stressed_funding_need_26w_vnd)} VND "
            f"(chênh lệch {comp.funding_need_26w_delta_vnd:+,} VND); "
            f"tuần âm đầu tiên: {comp.baseline_first_negative_week or 'không'} → "
            f"{comp.stressed_first_negative_week or 'không'}."
        )
    status_text = {
        "broken": "Phương án gốc không còn đáp ứng trong kịch bản này.",
        "safe": "Phương án gốc vẫn đáp ứng theo mô phỏng số dư cuối tuần.",
        "no_baseline_plan": "Hồ sơ gốc chưa có phương án vay khả thi.",
        "insufficient_evidence": "Khoản thu vượt tuần 26, cần thêm dữ liệu để đánh giá nguồn trả.",
        "not_applicable": "Hồ sơ gốc không khuyến nghị vay.",
    }
    lines.append(status_text[result.repayment_status])
    original = result.original_under_stress
    if result.repayment_broken and original and original.funding_gap_vnd:
        lines.append(
            f"Giữ nguyên khoản vay sẽ còn thiếu {fmt_int(original.funding_gap_vnd)} VND "
            "so với nhu cầu vốn có tính dự phòng."
        )
    revised = result.recalculated_repayment
    if revised and result.stressed_top and result.stressed_top.ready:
        lines.append(
            f"Phương án tính lại đạt kiểm tra theo tuần với khoản vay "
            f"{fmt_int(revised.principal_vnd)} VND, tất toán dự kiến {revised.payoff_date}."
        )
    if result.risk_increased:
        lines.append("Rủi ro thanh khoản/nhu cầu vốn TĂNG dưới kịch bản chậm thu.")

    if result.affected_repayment_sources:
        lines.append("Thay đổi ở các khoản thu:")
        affected = sorted(
            result.affected_repayment_sources, key=lambda source: source.record_id != sc.invoice_id
        )
        for src in affected[:3]:
            lines.append(f"- {src.record_id} ({fmt_int(src.amount_vnd)} VND). {src.detail}")

    if result.non_credit_alternatives:
        lines.append("Phương án phi tín dụng ưu tiên (Vay ít hơn / Không vay):")
        for lever in result.non_credit_alternatives[:3]:
            lines.append(
                f"- {lever.title} ({fmt_int(lever.potential_amount_vnd)} VND): {lever.description}"
            )

    for suggestion in result.adjustments:
        lines.append(f"- {suggestion.detail}")
    if result.stressed_analysis.missing_credit_docs:
        lines.append("Hồ sơ còn thiếu: " + ", ".join(result.stressed_analysis.missing_credit_docs))
    return "\n".join(lines)
