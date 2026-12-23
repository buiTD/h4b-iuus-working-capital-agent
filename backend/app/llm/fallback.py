"""Deterministic fallback: parse RM questions and narrate engine results without an LLM."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.cashflow.models import CaseCashflowAnalysis
from app.diagnosis.models import DiagnosisReport, OptimizeLeverRequest
from app.formatting import fmt_vnd_short
from app.llm.guardrails import (
    extract_invoice_tokens,
    extract_raw_delay_days_from_text,
    normalize_vietnamese,
)
from app.llm.models import AdvisoryScenarioContext, SuggestedScenario
from app.stress.models import StressTestResponse

_STRESS_HINT = re.compile(r"\b(?:cham|tre|delay|stress|ve muon)\b")
_MAIN_SOURCE_HINTS = ("nguon thu chinh", "nguon tra chinh", "nguon tra no chinh")
_INVOICE_SUFFIX = re.compile(r"\bhoa don\s+(?:so\s+)?(\d{2,6})\b")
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


_SHORT_FOLLOW_UP = re.compile(r"^(?:con\s+)?\d{1,3}\s+ngay(?:\s+thi sao)?[?.\s]*$")


def requests_root_cause(message: str) -> bool:
    """Recognize an explicit request for diagnosis alongside a simulation."""
    text = normalize_vietnamese(message)
    return any(hint in text for hint in ("nguyen nhan", "vi sao thieu tien", "tai sao thieu tien"))


def parse_rm_question(
    message: str,
    candidate_invoice_ids: list[str],
    context: AdvisoryScenarioContext | None = None,
    *,
    named_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Map a free-text RM question to a structured action without any LLM call."""
    lowered = normalize_vietnamese(message)
    delay_days = extract_raw_delay_days_from_text(message)
    explicit = extract_invoice_tokens(message)
    suffix = _INVOICE_SUFFIX.search(lowered)
    follow_up = context is not None and (
        any(hint in lowered for hint in _FOLLOW_UP_HINTS)
        or _SHORT_FOLLOW_UP.fullmatch(lowered.strip()) is not None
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
            if named_ids is not None:
                invoice_id = named_ids[0] if len(named_ids) == 1 else None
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


@dataclass(frozen=True)
class NamedInvoiceChoices:
    largest: tuple[str, ...]
    primary: tuple[str, ...]

    @classmethod
    def from_analysis(cls, analysis: CaseCashflowAnalysis) -> NamedInvoiceChoices:
        candidates = analysis.stress_candidates
        max_amount = max((candidate.amount_vnd for candidate in candidates), default=None)
        sources = (
            {source.record_id for source in analysis.top_option.repayment_sources}
            if analysis.top_option
            else set()
        )
        return cls(
            largest=tuple(c.record_id for c in candidates if c.amount_vnd == max_amount),
            primary=tuple(c.record_id for c in candidates if c.record_id in sources),
        )

    def for_question(self, message: str) -> tuple[str, ...] | None:
        text = normalize_vietnamese(message)
        if extract_invoice_tokens(message) or _INVOICE_SUFFIX.search(text):
            return None
        is_largest = "lon nhat" in text or "hoa don dau" in text
        is_primary = any(hint in text for hint in _MAIN_SOURCE_HINTS)
        if is_primary:
            return self.primary
        if is_largest:
            return self.largest
        return None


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
        (0, 14, "Thử chậm 14 ngày"),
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
    """Answer with the case recommendation and the evidence behind it."""
    headline = {
        "conditional_financing": "Có thể cân nhắc vay nếu xác minh được nguồn trả và hồ sơ.",
        "defer_and_restructure": "Nên xử lý lại dòng tiền trước khi cân nhắc vay.",
        "do_not_borrow_structural": "Chưa nên vay vì hoạt động kinh doanh đang thiếu tiền kéo dài.",
        "no_action": "Dự báo hiện tại chưa cho thấy nhu cầu vay thêm.",
        "monitor_buffer": "Nên theo dõi số dư so với mức dự phòng trước khi quyết định vay.",
        "partial_financing": "Khoản vay khả thi chỉ bù được một phần nhu cầu vốn.",
        "no_feasible_credit": "Chưa có phương án vay khả thi cho hồ sơ này.",
    }.get(analysis.decision, "Cần đối chiếu thêm dòng tiền và nguồn trả trước khi quyết định vay.")
    need = fmt_vnd_short(analysis.forecast.funding_need_26w_vnd)
    lines = [f"{headline} Nhu cầu vốn dự kiến trong 26 tuần là {need}."]
    top = analysis.top_option
    if top and analysis.decision in {"conditional_financing", "partial_financing"}:
        amount = fmt_vnd_short(top.amount_vnd)
        option = f"{top.ten_san_pham} ({top.ma_san_pham}) đang xếp đầu với {amount}."
        if top.estimated_cost_vnd is not None:
            option += f" Chi phí ước tính {fmt_vnd_short(top.estimated_cost_vnd)}."
        if top.repayment_sources:
            source = top.repayment_sources[0]
            receipt = fmt_vnd_short(source.amount_vnd)
            option += f" Một nguồn trả dự kiến là {source.record_id} ({receipt})."
        lines.append(option)
    if analysis.missing_credit_docs:
        lines.append("Hồ sơ còn thiếu " + ", ".join(analysis.missing_credit_docs) + ".")
    return "\n\n".join(lines)


def narrate_diagnosis(report: DiagnosisReport) -> str:
    """Summarize the strongest findings and relevant non-credit options."""
    severity = {"critical": 0, "warning": 1, "info": 2}
    findings = sorted(report.findings, key=lambda finding: severity.get(finding.severity, 3))
    lines = [finding.detail for finding in findings[:2]]
    if report.levers:
        choices = ", ".join(lever.title.lower() for lever in report.levers[:2])
        lines.append(f"Để giảm nhu cầu vay, có thể thử {choices}.")
    return "\n\n".join(lines) or "Chưa có thêm yếu tố nổi bật cần lưu ý trong dự báo."


def narrate_stress_result(result: StressTestResponse) -> str:
    """Lead with the simulated impact and keep the evidence in later paragraphs."""
    sc = result.scenario
    status = {
        "broken": "Phương án vay ban đầu không còn đáp ứng nhu cầu trong kịch bản này.",
        "safe": "Phương án vay ban đầu vẫn đáp ứng theo dự báo số dư cuối tuần.",
        "no_baseline_plan": "Hồ sơ ban đầu chưa có phương án vay khả thi.",
        "insufficient_evidence": "Cần thêm dữ liệu vì khoản thu nằm ngoài kỳ dự báo.",
        "not_applicable": "Khuyến nghị ban đầu là chưa vay thêm.",
    }[result.repayment_status]
    context = f"Nếu hóa đơn {sc.invoice_id} về chậm {sc.delay_days} ngày"
    comp = result.comparison
    if result.mapping_status == "horizon_exceeded" or not comp:
        headline = f"{context}: {status}"
    else:
        need = fmt_vnd_short(comp.stressed_funding_need_26w_vnd)
        delta = comp.funding_need_26w_delta_vnd
        if delta > 0:
            impact = f"tăng thêm {fmt_vnd_short(delta)}, lên {need}"
        elif delta < 0:
            impact = f"giảm {fmt_vnd_short(abs(delta))}, còn {need}"
        else:
            impact = f"vẫn ở mức {need}"
        headline = f"{context}, nhu cầu vốn 26 tuần {impact}. {status}"

    lines = [headline]
    original = result.original_under_stress
    if result.repayment_broken and original and original.funding_gap_vnd:
        lines.append(
            f"Nếu giữ khoản vay cũ, dự báo còn thiếu {fmt_vnd_short(original.funding_gap_vnd)}."
        )
    revised = result.recalculated_repayment
    if revised and result.stressed_top and result.stressed_top.ready:
        payoff = date.fromisoformat(revised.payoff_date).strftime("%d/%m/%Y")
        lines.append(
            f"Phương án tính lại đáp ứng dự báo số dư theo tuần với khoản vay "
            f"{fmt_vnd_short(revised.principal_vnd)}. Dự kiến tất toán ngày {payoff}."
        )
    if result.non_credit_alternatives:
        choices = ", ".join(lever.title.lower() for lever in result.non_credit_alternatives[:2])
        lines.append(f"Nếu muốn giảm khoản vay, có thể xem thêm {choices}.")
    return "\n\n".join(lines)
