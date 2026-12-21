"""Deterministic cash-flow forecast, option pricing, and repayment stress testing."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from app.cashflow.data_controls import compute_data_controls
from app.cashflow.decision_matrix import classify_decision_branch
from app.cashflow.models import (
    CaseCashflowAnalysis,
    CashflowForecast,
    ChecklistItem,
    DeferredPayable,
    FinancialShock,
    ForecastEvidence,
    OptimizeRequest,
    PricingEvidence,
    ProductOptionEvaluation,
    RepaymentSource,
    ScenarioResult,
    ScoreComponent,
    ScoreEvidence,
    ScreeningCounts,
    StructuralGate,
    VPBankConditions,
    WeeklyBalance,
)
from app.db import get_readonly_connection, parse_int
from app.formatting import fmt_dec, fmt_int
from app.mocks.models import Provenance
from app.rules.appendix_a import (
    INVENTORY_OR_HARD_TYPES,
    VPB_REV_UNSECURED_CAP_VND,
    AppendixARuleEngine,
    evaluate_product_eligibility,
    is_product_in_advisory_scope,
)
from app.rules.models import CaseProfile, FinancingProduct

MILLION = Decimal(1_000_000)
MIN_BUFFER_VND = Decimal(30_000_000)
BUFFER_DAYS = 14
BUFFER_ROUNDING_VND = Decimal(1000)
MIN_LOAN_AMOUNT_VND = 50_000_000
# Dataset conditions from recommendation-logic.md (outside Appendix A / practice set):
# (D11) sized amount >= 50M VND; (D12) two-tier tenor control per BRD Section 8.5:
# an unconditional (ready) plan requires days_used <= catalogue tenor; D12
# (ineligible > 1.5x, -25 score > 1.25x) applies to conditional candidates only.
TENOR_PENALTY_THRESHOLD = Decimal("1.25")
TENOR_EXCLUSION_THRESHOLD = Decimal("1.5")
TENOR_SCORE_PENALTY = 25
COVERAGE_SHORTLIST = 0.70
COVERAGE_PARTIAL = 0.45
EBITDA_CORROBORATION_MONTHS = 6
BANK_RETRIEVED_DOCS = {"sao_ke", "uy_quyen_cic"}
CUSTOMER_SUPPLIED_DOCS = {"dk_kd", "dk_hkd", "to_khai_thue", "bctc"}
# Limit / overdraft / working-capital cashflow products: per recommendation-logic,
# days_used is measured to the week the baseline balance recovers above buffer.
CASHFLOW_BASED_SOURCES = {
    "han_muc_hien_huu",
    "tsbd_cung",
    "tin_chap",
    "tin_chap_co_dieu_kien",
    "hang_ton_hoac_tsbd",
}
# E-invoice overdraft: repaid from named invoice collections, not buffer recovery.
SOURCE_DATED_OVERRIDES = {"P-VPB-OD-HDDT"}


def _rounded(value: Decimal, unit: Decimal, method: Any = ROUND_HALF_UP) -> int:
    return int((value / unit).quantize(Decimal(1), rounding=method) * unit)


class CashflowAnalysisEngine:
    """Read-only SQLite evaluator for T-01, T-08, T-09, and T-44 business logic."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._rules = AppendixARuleEngine(self._db_path)

    def forecast(
        self,
        sme_id: str,
        weekly_override: list[dict[str, Any]] | None = None,
        opening_override: int | None = None,
    ) -> CashflowForecast:
        """Compute 26-week Reference Cash Position B(k) and funding needs (T-01, T-09)."""
        case = self._rules.load_case(sme_id)
        with get_readonly_connection(self._db_path) as conn:
            case_row = conn.execute(
                "SELECT tien_kha_dung_vnd, chi_phi_van_hanh_thang_vnd "
                "FROM working_capital_cases WHERE sme_id = ?",
                (case.sme_id,),
            ).fetchone()
            weekly = (
                weekly_override
                if weekly_override is not None
                else self._load_weekly(conn, case.sme_id)
            )
        opening = (
            opening_override
            if opening_override is not None
            else parse_int(case_row["tien_kha_dung_vnd"] if case_row else 0)
        )
        monthly_opex = parse_int(case_row["chi_phi_van_hanh_thang_vnd"] if case_row else 0)

        series: list[WeeklyBalance] = []
        balance = opening
        for row in weekly:
            k = parse_int(row["tuan"])
            if k != len(series) + 1:
                raise ValueError(f"Tuần trùng hoặc bị thiếu tại tuần {k}")
            inflow = parse_int(row["thu_ky_vong_vnd"])
            outflow = parse_int(row["chi_ky_vong_vnd"])
            balance += inflow - outflow
            series.append(
                WeeklyBalance(
                    week=k,
                    start=str(row["ngay_bat_dau"]),
                    end=str(row["ngay_ket_thuc"]),
                    inflow_vnd=inflow,
                    outflow_vnd=outflow,
                    balance_vnd=balance,
                )
            )
        if len(series) != 26:
            raise ValueError(f"Hồ sơ {case.sme_id} cần đủ 26 tuần dự báo, hiện có {len(series)}")

        low = min(series, key=lambda row: row.balance_vnd)
        negative = [row for row in series if row.balance_vnd < 0]
        buffer = _rounded(
            max(MIN_BUFFER_VND, Decimal(BUFFER_DAYS) * Decimal(monthly_opex) / Decimal(30)),
            BUFFER_ROUNDING_VND,
        )
        gaps: list[list[int]] = []
        for row in negative:
            if gaps and row.week == gaps[-1][-1] + 1:
                gaps[-1].append(row.week)
            else:
                gaps.append([row.week])

        buffer_breach = [row.week for row in series if row.balance_vnd < buffer]
        recovers_after_13w = all(row.balance_vnd >= buffer for row in series[13:])

        return CashflowForecast(
            sme_id=case.sme_id,
            opening_balance_vnd=opening,
            weeks=series,
            lowest_balance_vnd=low.balance_vnd,
            lowest_week=low.week,
            first_negative_week=negative[0].week if negative else None,
            negative_week_gaps=gaps,
            safety_buffer_vnd=buffer,
            factual_deficit_vnd=max(0, -low.balance_vnd),
            funding_need_13w_vnd=_rounded(
                max(
                    Decimal(0),
                    Decimal(buffer) - min(r.balance_vnd for r in series[:13]),
                ),
                MILLION,
                ROUND_CEILING,
            ),
            funding_need_26w_vnd=_rounded(
                max(Decimal(0), Decimal(buffer) - low.balance_vnd),
                MILLION,
                ROUND_CEILING,
            ),
            buffer_breach_weeks=buffer_breach,
            recovers_above_buffer_after_13w=recovers_after_13w,
            calculation=ForecastEvidence(
                monthly_operating_expense_vnd=monthly_opex,
                buffer_days=BUFFER_DAYS,
                buffer_floor_vnd=int(MIN_BUFFER_VND),
                buffer_rounding_vnd=int(BUFFER_ROUNDING_VND),
                funding_rounding_vnd=int(MILLION),
            ),
            provenance=Provenance(
                source_system="reference_cash_position_engine",
                source_tables=["working_capital_cases", "weekly_cashflow_forecast"],
                record_ids=[case.case_id],
                query_sme_id=case.sme_id,
            ),
        )

    def forecast_with_branch(self, sme_id: str) -> CashflowForecast:
        """Forecast plus the BR-02 decision-matrix branch for the Decision Banner."""
        flow = self.forecast(sme_id)
        flow.decision_branch = classify_decision_branch(
            flow, structural_gate_met=self._structural_confirmed(sme_id, flow)
        )
        return flow

    def _structural_confirmed(self, sme_id: str, flow: CashflowForecast) -> bool:
        """Unified structural gate (8.2): margin breach + need > opex + EBITDA trend."""
        with get_readonly_connection(self._db_path) as conn:
            row = conn.execute(
                "SELECT loi_nhuan_gop_pct, chi_phi_van_hanh_tren_doanh_thu, "
                "chi_phi_van_hanh_thang_vnd FROM working_capital_cases WHERE sme_id = ?",
                (sme_id,),
            ).fetchone()
            try:
                loss_months = conn.execute(
                    "SELECT COUNT(*) FROM monthly_financials WHERE sme_id = ? "
                    "AND CAST(ebitda_vnd AS INTEGER) < 0",
                    (sme_id,),
                ).fetchone()[0]
            except sqlite3.OperationalError:
                loss_months = 0
        if row is None:
            return False
        delta = Decimal(str(row["loi_nhuan_gop_pct"] or "0")) - Decimal(
            str(row["chi_phi_van_hanh_tren_doanh_thu"] or "0")
        )
        opex = Decimal(str(row["chi_phi_van_hanh_thang_vnd"] or "0"))
        gate_met = delta < Decimal("-0.005") and Decimal(flow.funding_need_26w_vnd) > opex
        return gate_met and int(loss_months) >= EBITDA_CORROBORATION_MONTHS

    def analyze(
        self,
        sme_id: str,
        scenario: tuple[str, int] | None = None,
        *,
        non_credit: OptimizeRequest | None = None,
        shock: FinancialShock | None = None,
    ) -> CaseCashflowAnalysis:
        """Run full analysis: forecast, stress scenario, option sizing, and VPBank alternative."""
        case = self._rules.load_case(sme_id)
        products = [p for p in self._rules.load_products() if is_product_in_advisory_scope(case, p)]
        with get_readonly_connection(self._db_path) as conn:
            weekly = self._load_weekly(conn, case.sme_id)
            ar = self._load_rows(conn, "accounts_receivable", case.sme_id)
            ap = self._load_rows(conn, "accounts_payable", case.sme_id)
            orders = self._load_rows(conn, "sales_orders", case.sme_id)
            checklist_rows = conn.execute(
                "SELECT ma_ho_so, ten_ho_so, trang_thai FROM credit_file_items WHERE sme_id = ?",
                (case.sme_id,),
            ).fetchall()
            checklist = [
                ChecklistItem(
                    ma_ho_so=str(r["ma_ho_so"]),
                    ten_ho_so=str(r["ten_ho_so"]),
                    trang_thai=str(r["trang_thai"]),
                    source=(
                        "bank_retrieved"
                        if str(r["ma_ho_so"]) in BANK_RETRIEVED_DOCS
                        else "customer_supplied"
                        if str(r["ma_ho_so"]) in CUSTOMER_SUPPLIED_DOCS
                        else "unknown"
                    ),
                    missing=str(r["trang_thai"]) == "thieu",
                )
                for r in checklist_rows
            ]
            missing = [item.ten_ho_so for item in checklist if item.missing]
            pnl = self._load_rows(conn, "monthly_financials", case.sme_id)
            pricing_rows = {
                str(r["ma_san_pham"]): r
                for r in conn.execute(
                    "SELECT ma_san_pham, lai_suat_nam_toi_thieu, lai_suat_nam_toi_da, "
                    "phi_khoan_vay_pct, so_ngay_giai_ngan, ky_han_toi_da_ngay "
                    "FROM financing_products"
                ).fetchall()
            }
            case_extra = conn.execute(
                "SELECT ngay_danh_gia, tien_kha_dung_vnd, chi_phi_van_hanh_thang_vnd, "
                "loi_nhuan_gop_pct, chi_phi_van_hanh_tren_doanh_thu, lai_suat_han_muc_hien_huu, "
                "ngay_chi_trong_yeu, so_ngay_co_the_tu_xoay "
                "FROM working_capital_cases WHERE sme_id = ?",
                (case.sme_id,),
            ).fetchone()

        baseline = self.forecast(case.sme_id)
        non_credit_actions: list[str] = []
        deferred_payables: list[DeferredPayable] = []
        if non_credit is not None:
            from app.diagnosis.non_credit import NonCreditOptimizer

            opening, non_credit_actions, deferred_payables = NonCreditOptimizer.apply_changes(
                non_credit, baseline, weekly, ar, ap
            )
            baseline = self.forecast(case.sme_id, weekly_override=weekly, opening_override=opening)
        if shock and shock.kind == "credit_changed":
            if shock.credit_group is None:
                raise ValueError("Chọn nhóm nợ CIC mô phỏng.")
            case = case.model_copy(update={"nhom_no_cic": shock.credit_group})
        if shock and shock.kind == "document_expired":
            if not any(
                item.ma_ho_so == shock.document_code and not item.missing for item in checklist
            ):
                raise ValueError("Chọn một chứng từ hiện đang có trong hồ sơ.")
            checklist = [
                item.model_copy(update={"trang_thai": "het_han_mo_phong", "missing": True})
                if item.ma_ho_so == shock.document_code
                else item
                for item in checklist
            ]
            missing = [item.ten_ho_so for item in checklist if item.missing]
        if shock and shock.kind in {"unexpected_expense", "revenue_decline"}:
            _apply_weekly_shock(weekly, shock)
        scenario_info: ScenarioResult | None = None
        if scenario is not None:
            invoice_id, days = scenario
            candidates = self._stress_candidates(ar, weekly)
            candidate_ids = {c.record_id for c in candidates}
            if type(days) is not int or not 1 <= days <= 28 or invoice_id not in candidate_ids:
                raise ValueError(
                    "Chọn hóa đơn trong danh sách stress_candidates và số ngày chậm từ 1 đến 28"
                )
            selected = next(r for r in ar if str(r["invoice_id"]) == invoice_id)
            weekly, revised = apply_invoice_delay(weekly, selected, days)
            ar = [
                dict(r, ngay_thu_du_kien=revised) if str(r["invoice_id"]) == invoice_id else r
                for r in ar
            ]
            horizon_exceeded = revised > str(weekly[-1]["ngay_ket_thuc"])
            scenario_info = ScenarioResult(
                invoice_id=invoice_id,
                delay_days=days,
                original_date=str(selected["ngay_thu_du_kien"]),
                revised_date=revised,
                base_lowest_balance_vnd=baseline.lowest_balance_vnd,
                base_funding_need_vnd=baseline.funding_need_26w_vnd,
                horizon_exceeded=horizon_exceeded,
            )
        if shock and shock.kind == "payment_received":
            selected = next((row for row in ar if str(row["invoice_id"]) == shock.invoice_id), None)
            if selected is None or parse_int(selected["con_lai_vnd"]) <= 0:
                raise ValueError("Chọn khoản phải thu còn dư của hồ sơ.")
            received_date = str(weekly[0]["ngay_bat_dau"])
            original_date = date.fromisoformat(str(selected["ngay_thu_du_kien"]))
            advance = (date.fromisoformat(received_date) - original_date).days
            if advance > 0:
                raise ValueError("Khoản thu này nằm trước kỳ dự báo mô phỏng.")
            weekly, _ = apply_invoice_delay(weekly, selected, advance)
            selected["con_lai_vnd"] = 0
            if scenario_info and scenario_info.invoice_id == shock.invoice_id:
                scenario_info = None

        flow = (
            self.forecast(
                case.sme_id, weekly_override=weekly, opening_override=baseline.opening_balance_vnd
            )
            if scenario or shock
            else baseline
        )
        evaluations = [
            self._evaluate_option(
                case, case_extra, p, pricing_rows[p.ma_san_pham], flow, ar, orders
            )
            for p in products
        ]
        if deferred_payables or (scenario_info and scenario_info.horizon_exceeded):
            for option in evaluations:
                if option.ready:
                    option.ready = False
                    option.risk_note = (
                        "Có khoản thu hoặc chi ngoài 26 tuần. Cần thêm dữ liệu để xác minh."
                    )
        eligible = sorted((o for o in evaluations if o.eligible), key=_option_rank)
        ineligible = [o for o in evaluations if not o.eligible]
        top = eligible[0] if eligible and flow.funding_need_26w_vnd > 0 else None

        gross_delta = Decimal(str(case_extra["loi_nhuan_gop_pct"] or "0")) - Decimal(
            str(case_extra["chi_phi_van_hanh_tren_doanh_thu"] or "0")
        )
        opex = Decimal(str(case_extra["chi_phi_van_hanh_thang_vnd"] or "0"))
        revenue = Decimal(case.doanh_thu_12_thang_vnd)
        monthly_shortfall = _rounded(
            max(Decimal(0), -gross_delta * revenue / Decimal(12)), Decimal(1)
        )
        loss_months = sum(1 for r in pnl if Decimal(str(r["ebitda_vnd"] or "0")) < 0)

        margin_condition = gross_delta < Decimal("-0.005")
        need_exceeds = Decimal(flow.funding_need_26w_vnd) > opex
        gate_met = margin_condition and need_exceeds
        corroborates = loss_months >= EBITDA_CORROBORATION_MONTHS
        conflict = gate_met != corroborates
        structural_confirmed = gate_met and corroborates
        if structural_confirmed:
            gate_note = (
                "Biên gộp trừ chi phí vận hành/doanh thu = "
                f"{fmt_dec(float(gross_delta * 100), 2)}% "
                f"và EBITDA âm {loss_months}/12 tháng: lỗ vận hành cơ cấu được xác nhận."
            )
        elif gate_met and not corroborates:
            gate_note = (
                "Biên gộp cho thấy lỗ cơ cấu "
                f"({fmt_dec(float(gross_delta * 100), 2)}%) nhưng EBITDA "
                f"chỉ âm {loss_months}/12 tháng: bằng chứng mâu thuẫn, cần RM xem xét "
                "thay vì tự động phê chuẩn hoặc từ chối khoản vay."
            )
        else:
            gate_note = (
                f"Biên gộp không vi phạm ngưỡng lỗ cơ cấu nhưng EBITDA âm "
                f"{loss_months}/12 tháng: theo dõi xu hướng, cần RM xác nhận trước khi tư vấn."
            )
        structural_gate = StructuralGate(
            margin_condition_met=margin_condition,
            need_exceeds_opex=need_exceeds,
            gate_met=gate_met,
            ebitda_negative_months=loss_months,
            ebitda_corroborates=corroborates,
            conflict=conflict,
            rm_review_required=conflict,
            note=gate_note,
        )

        decision = "defer_and_restructure"
        if deferred_payables or (scenario_info and scenario_info.horizon_exceeded):
            decision = "insufficient_evidence"
        elif flow.funding_need_26w_vnd <= 0:
            decision = "no_action"
        elif not flow.first_negative_week:
            decision = "monitor_buffer"
        elif structural_confirmed:
            decision = "do_not_borrow_structural"
        elif top and top.ready:
            decision = "conditional_financing"
        elif not eligible:
            decision = "no_feasible_credit"
        else:
            best_coverage = max((o.coverage_ratio for o in eligible), default=0.0)
            if best_coverage < COVERAGE_PARTIAL:
                decision = "no_feasible_credit"
            elif best_coverage < COVERAGE_SHORTLIST:
                decision = "partial_financing"

        branch = classify_decision_branch(flow, structural_gate_met=structural_confirmed)
        data_controls = compute_data_controls(self._db_path, case.sme_id)

        vpb = [o for o in evaluations if o.nha_cung_cap == "VPBank"]
        alternative: ProductOptionEvaluation | None = None
        if case.pham_vi_tu_van == "thi_truong" and top and top.nha_cung_cap != "VPBank" and vpb:
            alternative = sorted(vpb, key=lambda o: (not o.eligible, _option_rank(o)))[0]
            alternative.reason_gap = _vpbank_gap_reason(alternative, top)
            alternative.improvement_conditions = _vpbank_conditions(alternative, top)

        return CaseCashflowAnalysis(
            sme_id=case.sme_id,
            loai_hinh=case.loai_hinh,
            pham_vi_tu_van=case.pham_vi_tu_van,
            decision=decision,
            total_ar_vnd=sum(parse_int(r["con_lai_vnd"]) for r in ar),
            total_ap_vnd=sum(parse_int(r["con_lai_vnd"]) for r in ap),
            forecast=flow,
            gross_margin_delta_pct=float(gross_delta * 100),
            monthly_operating_shortfall_vnd=monthly_shortfall,
            negative_ebitda_months=loss_months,
            top_option=top,
            ranked_options=eligible,
            ineligible_options=ineligible,
            vpbank_alternative=alternative,
            non_credit=non_credit,
            non_credit_actions=non_credit_actions,
            deferred_payables=deferred_payables,
            screening_counts=ScreeningCounts(
                products_in_scope=len(evaluations),
                appendix_a_passed=sum(
                    o.eligible or o.first_rule_id in {"D11", "D12"} for o in evaluations
                ),
                sizing_passed=len(eligible) if flow.funding_need_26w_vnd > 0 else None,
                repayment_ready=sum(o.ready for o in eligible),
            ),
            missing_credit_docs=missing,
            stress_candidates=self._stress_candidates(ar, weekly),
            scenario=scenario_info,
            decision_branch=branch,
            structural_gate=structural_gate,
            data_controls=data_controls,
            checklist=checklist,
        )

    def _evaluate_option(
        self,
        case: CaseProfile,
        case_extra: sqlite3.Row,
        product: FinancingProduct,
        pricing: sqlite3.Row,
        flow: CashflowForecast,
        ar: list[dict[str, Any]],
        orders: list[dict[str, Any]],
    ) -> ProductOptionEvaluation:
        rule = evaluate_product_eligibility(case, product)
        delay = parse_int(pricing["so_ngay_giai_ngan"])
        tenor = parse_int(pricing["ky_han_toi_da_ngay"])
        row = ProductOptionEvaluation(
            ma_san_pham=product.ma_san_pham,
            nha_cung_cap=product.nha_cung_cap,
            ten_san_pham=product.ten_san_pham,
            nhom=product.nhom,
            co_so_lai_suat=product.co_so_lai_suat,
            eligible=rule.eligible,
            first_rule_id=rule.first_rule_id,
            first_reason=rule.first_reason,
            tenor_days=tenor,
            risk_note="Sản phẩm vướng điều kiện Appendix A" if not rule.eligible else "",
        )
        if not rule.eligible or flow.funding_need_26w_vnd <= 0:
            return row

        opening_day = date.fromisoformat(str(case_extra["ngay_danh_gia"] or "2026-12-03"))
        target_week = flow.first_negative_week or flow.lowest_week
        first_week = flow.weeks[target_week - 1]
        deadline = date.fromisoformat(first_week.end)
        critical_raw = str(case_extra["ngay_chi_trong_yeu"] or "").strip()
        if critical_raw:
            deadline = min(deadline, date.fromisoformat(critical_raw))
        earliest = opening_day + timedelta(days=delay)
        draw = max(earliest, deadline)

        cap = product.han_muc_toi_da_vnd
        if product.nguon_tai_san == "han_muc_hien_huu" and not cap:
            cap = case.han_muc_chua_dung_vnd
        if rule.effective_cap_vnd is not None:
            cap = min(cap, rule.effective_cap_vnd)
        if product.ma_san_pham == "P-VPB-REV" and (
            case.loai_tsbd not in INVENTORY_OR_HARD_TYPES or case.gia_tri_tsbd_vnd <= 0
        ):
            cap = min(cap, VPB_REV_UNSECURED_CAP_VND)

        amount = min(flow.funding_need_26w_vnd, cap)
        if amount < MIN_LOAN_AMOUNT_VND:
            row.eligible = False
            row.first_rule_id = "D11"
            row.first_reason = (
                f"Số tiền định lượng {fmt_int(amount)} VND dưới mức tối thiểu 50.000.000 VND"
            )
            row.risk_note = "Nhu cầu quá nhỏ so với sàn khoản vay; ưu tiên phương án phi tín dụng"
            return row

        sources: list[RepaymentSource] = []
        source_total = 0
        payoff: date | None = None
        cost: int | None = None
        annual: Decimal | None = None
        pricing_evidence: PricingEvidence | None = None
        days_used: int | None = None
        repay_feasible = False

        cashflow_based = (
            product.nguon_tai_san in CASHFLOW_BASED_SOURCES
            and product.ma_san_pham not in SOURCE_DATED_OVERRIDES
        )
        row.repayment_basis = "cashflow_recovery" if cashflow_based else "named_receipts"
        if cashflow_based:
            recovery = next(
                (
                    w
                    for w in flow.weeks
                    if w.end >= draw.isoformat() and w.balance_vnd >= flow.safety_buffer_vnd
                ),
                None,
            )
            if recovery is not None:
                payoff = date.fromisoformat(recovery.end)
                days_used = max(7, (payoff - draw).days)
                annual, cost, pricing_evidence = _price_loan(
                    case, case_extra, product, pricing, amount, days_used
                )
                post_pay = [w.balance_vnd for w in flow.weeks if w.end >= payoff.isoformat()]
                repay_feasible = bool(post_pay) and min(post_pay) >= cost
                sources = [
                    s
                    for s in repayment_sources(ar, orders, product.nguon_tai_san)
                    if date.fromisoformat(s.expected_date) >= draw
                ][:3]
        else:
            for item in repayment_sources(ar, orders, product.nguon_tai_san):
                receipt = date.fromisoformat(item.expected_date)
                days = max(7, (receipt - draw).days)
                if receipt < draw:
                    continue
                sources.append(item)
                source_total += item.amount_vnd
                due = draw + timedelta(days=days)
                rate, fee, breakdown = _price_loan(case, case_extra, product, pricing, amount, days)
                post_pay = [w.balance_vnd for w in flow.weeks if w.end >= due.isoformat()]
                if source_total >= amount + fee and post_pay and min(post_pay) >= fee:
                    payoff, cost, annual, days_used = due, fee, rate, days
                    pricing_evidence = breakdown
                    repay_feasible = True
                    break

        if days_used is not None and days_used > TENOR_EXCLUSION_THRESHOLD * tenor:
            row.eligible = False
            row.first_rule_id = "D12"
            row.first_reason = (
                f"Số ngày dùng vốn {days_used} vượt 1,5 lần kỳ hạn tối đa {tenor} ngày"
            )
            row.risk_note = "Kỳ hạn sản phẩm không phù hợp với chu kỳ thu tiền"
            return row

        beyond_tenor = days_used is not None and tenor > 0 and days_used > tenor
        timely = earliest <= deadline
        residual = max(0, flow.factual_deficit_vnd - amount)
        coverage = round(amount / flow.funding_need_26w_vnd, 4)
        coverage_band = (
            "shortlist"
            if coverage >= COVERAGE_SHORTLIST
            else "partial"
            if coverage >= COVERAGE_PARTIAL
            else "insufficient"
        )
        ready = (
            timely
            and residual == 0
            and payoff is not None
            and repay_feasible
            and amount >= flow.funding_need_26w_vnd
            and bool(sources)
            and not beyond_tenor
        )
        est_days = min(90, tenor)
        est_annual, est_cost, estimated_pricing = _price_loan(
            case, case_extra, product, pricing, amount, est_days
        )
        estimated_pricing.uses_estimated_days = True

        breach_after_payoff = False
        recovers_26 = True
        negative_after_financing = False
        if payoff is not None and cost is not None:
            adjusted = []
            for w in flow.weeks:
                bal = w.balance_vnd
                if w.end >= draw.isoformat():
                    bal += amount
                if w.end >= payoff.isoformat():
                    bal -= amount + cost
                adjusted.append(bal)
            post_payoff = [
                bal
                for w, bal in zip(flow.weeks, adjusted, strict=True)
                if w.end >= payoff.isoformat()
            ]
            breach_after_payoff = any(b < flow.safety_buffer_vnd for b in post_payoff)
            recovers_26 = bool(adjusted) and adjusted[-1] >= flow.safety_buffer_vnd
            negative_after_financing = any(b < 0 for b in adjusted)
            if negative_after_financing or (breach_after_payoff and not recovers_26):
                ready = False

        if payoff is None or not sources:
            sources = sources[:3]
            risk = "Thiếu nguồn hoặc số dư trả nợ sau tất toán"
        elif beyond_tenor:
            risk = (
                "Nguồn trả nợ đến sau kỳ hạn catalogue; chỉ xếp hạng có điều kiện, "
                "không khuyến nghị vô điều kiện (D12)"
            )
        elif not timely:
            risk = "Giải ngân trễ"
        elif residual:
            risk = "Chưa phủ đủ đáy thiếu hụt"
        elif amount < flow.funding_need_26w_vnd:
            risk = "Chưa phủ đủ nhu cầu vốn, cần xác nhận nguồn bổ sung"
        elif negative_after_financing:
            risk = "Số dư vẫn âm trong kỳ khi tính cả giải ngân và tất toán"
        elif breach_after_payoff and not recovers_26:
            risk = "Thủng buffer sau tất toán và không phục hồi; cần RM xem xét giảm thiểu"
        elif breach_after_payoff:
            risk = "Có tuần thủng buffer sau tất toán nhưng phục hồi trước tuần 26; cần theo dõi"
        else:
            risk = "Cần xác minh lịch thu và chứng từ trước khi tư vấn"

        row.amount_vnd = amount
        row.residual_deficit_vnd = residual
        row.coverage_ratio = coverage
        row.coverage_band = coverage_band
        row.earliest_disbursement_date = earliest.isoformat()
        row.draw_date = draw.isoformat()
        row.deadline_date = deadline.isoformat()
        row.timely = timely
        row.days_used = days_used
        row.annual_rate = float(annual) if annual is not None else None
        row.estimated_cost_vnd = cost if cost is not None else est_cost
        row.pricing_evidence = (
            pricing_evidence if pricing_evidence is not None else estimated_pricing
        )
        row.payoff_date = payoff.isoformat() if payoff else None
        row.repayment_sources = sources
        row.ready = ready
        row.risk_note = risk
        row.beyond_catalogue_tenor = beyond_tenor
        row.buffer_breach_after_payoff = breach_after_payoff
        row.buffer_recovers_by_week26 = recovers_26
        if est_annual is not None and row.annual_rate is None:
            row.annual_rate = float(est_annual)
        row.score_evidence = _score_option(
            amount=amount,
            funding_need=flow.funding_need_26w_vnd,
            cost_vnd=cost if cost is not None else est_cost,
            disbursement_days=delay,
            days_remaining=(
                min((deadline - opening_day).days, 4)
                if flow.first_negative_week == 1
                else (deadline - opening_day).days
            ),
            self_rotate_days=parse_int(case_extra["so_ngay_co_the_tu_xoay"]),
            days_used=days_used,
            tenor_days=tenor,
        )
        row.score = row.score_evidence.total
        return row

    @staticmethod
    def _load_weekly(conn: sqlite3.Connection, sme_id: str) -> list[dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM weekly_cashflow_forecast "
            "WHERE sme_id = ? ORDER BY CAST(tuan AS INTEGER)",
            (sme_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _load_rows(conn: sqlite3.Connection, table: str, sme_id: str) -> list[dict[str, Any]]:
        allowed = {
            "accounts_receivable",
            "accounts_payable",
            "sales_orders",
            "monthly_financials",
        }
        if table not in allowed:
            raise ValueError(f"Unsupported table: {table}")
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        if exists is None:
            return []
        rows = conn.execute(f"SELECT * FROM {table} WHERE sme_id = ?", (sme_id,)).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _stress_candidates(
        ar: list[dict[str, Any]], weekly: list[dict[str, Any]]
    ) -> list[RepaymentSource]:
        candidates: list[RepaymentSource] = []
        for row in ar:
            remaining = parse_int(row["con_lai_vnd"])
            expected = str(row["ngay_thu_du_kien"] or "").strip()
            if remaining <= 0 or not expected:
                continue
            if any(
                str(w["ngay_bat_dau"]) <= expected <= str(w["ngay_ket_thuc"])
                and remaining <= parse_int(w["thu_ky_vong_vnd"])
                for w in weekly
            ):
                candidates.append(
                    RepaymentSource(
                        record_id=str(row["invoice_id"]),
                        kind="accounts_receivable",
                        expected_date=expected,
                        amount_vnd=remaining,
                    )
                )
        candidates.sort(key=lambda c: (-c.amount_vnd, c.expected_date, c.record_id))
        return candidates[:5]


def repayment_sources(
    ar: list[dict[str, Any]], orders: list[dict[str, Any]], source: str
) -> list[RepaymentSource]:
    """List concrete invoices/orders matching the product's repayment asset source."""
    candidates: list[RepaymentSource] = []
    for row in ar:
        remaining = parse_int(row["con_lai_vnd"])
        expected = str(row["ngay_thu_du_kien"] or "").strip()
        if remaining <= 0 or not expected:
            continue
        if source in {"khoan_phai_thu", "chuoi_cung_ung"} and (
            not parse_int(row["xac_nhan_cong_no"]) or row["phan_loai_khach"] == "san_tmdt"
        ):
            continue
        if source == "chung_tu_xuat" and not parse_int(row["bo_chung_tu_xuat"]):
            continue
        if source == "san_tmdt" and row["phan_loai_khach"] != "san_tmdt":
            continue
        if source in {"don_hang", "nong_san"}:
            continue
        candidates.append(
            RepaymentSource(
                record_id=str(row["invoice_id"]),
                kind="accounts_receivable",
                expected_date=expected,
                amount_vnd=remaining,
            )
        )
    if source in {
        "don_hang",
        "tin_chap",
        "tin_chap_co_dieu_kien",
        "hang_ton_hoac_tsbd",
        "tsbd_cung",
        "han_muc_hien_huu",
    }:
        for row in orders:
            expected = str(row["ngay_thu_tien_du_kien"] or "").strip()
            if expected and (source != "don_hang" or parse_int(row["la_nguon_tai_tro_don_hang"])):
                candidates.append(
                    RepaymentSource(
                        record_id=str(row["order_id"]),
                        kind="sales_orders",
                        expected_date=expected,
                        amount_vnd=max(
                            0,
                            parse_int(row["gia_tri_hop_dong_vnd"])
                            - parse_int(row["da_tam_ung_vnd"]),
                        ),
                    )
                )
    return sorted(candidates, key=lambda c: (c.expected_date, c.record_id))


def apply_invoice_delay(
    weekly: list[dict[str, Any]], invoice: Mapping[str, Any], days: int
) -> tuple[list[dict[str, Any]], str]:
    """Move one modeled invoice receipt to a different date, preserving the amount."""
    changed = [dict(row) for row in weekly]
    original = str(invoice["ngay_thu_du_kien"])
    revised = (date.fromisoformat(original) + timedelta(days=days)).isoformat()
    amount = parse_int(invoice["con_lai_vnd"])
    source_week = next(
        (r for r in changed if str(r["ngay_bat_dau"]) <= original <= str(r["ngay_ket_thuc"])),
        None,
    )
    if source_week is None or parse_int(source_week["thu_ky_vong_vnd"]) < amount:
        raise ValueError("Khoản phải thu chưa thể đối chiếu với dòng thu của tuần gốc")
    source_week["thu_ky_vong_vnd"] = parse_int(source_week["thu_ky_vong_vnd"]) - amount
    destination = next(
        (r for r in changed if str(r["ngay_bat_dau"]) <= revised <= str(r["ngay_ket_thuc"])),
        None,
    )
    if destination is not None:
        destination["thu_ky_vong_vnd"] = parse_int(destination["thu_ky_vong_vnd"]) + amount
    return changed, revised


def _apply_weekly_shock(weekly: list[dict[str, Any]], shock: FinancialShock) -> None:
    row = weekly[shock.week - 1]
    if shock.kind == "unexpected_expense" and shock.amount_vnd is not None:
        row["chi_ky_vong_vnd"] = parse_int(row["chi_ky_vong_vnd"]) + shock.amount_vnd
    elif shock.kind == "revenue_decline" and shock.percent is not None:
        row["thu_ky_vong_vnd"] = parse_int(row["thu_ky_vong_vnd"]) * (100 - shock.percent) // 100
    else:
        raise ValueError("Nhập số tiền phát sinh hoặc tỷ lệ giảm dòng thu.")


def _price_loan(
    case: CaseProfile,
    case_extra: sqlite3.Row,
    product: FinancingProduct,
    pricing: sqlite3.Row,
    amount: int,
    days: int,
) -> tuple[Decimal, int, PricingEvidence]:
    if product.nguon_tai_san == "han_muc_hien_huu":
        annual = Decimal(str(case_extra["lai_suat_han_muc_hien_huu"] or "0"))
    else:
        factor = {"1": "0.15", "2": "0.55", "3": "0.85"}.get(str(case.nhom_no_cic), "1")
        weight = min(Decimal(1), Decimal(factor) + Decimal("0.10") * int(case.so_nam_hoat_dong < 3))
        low = Decimal(str(pricing["lai_suat_nam_toi_thieu"] or "0"))
        high = Decimal(str(pricing["lai_suat_nam_toi_da"] or "0"))
        annual = (low + (high - low) * weight).quantize(Decimal("0.0001"))
    fee_pct = Decimal(str(pricing["phi_khoan_vay_pct"] or "0"))
    interest_vnd = Decimal(amount) * annual * Decimal(days) / Decimal(365)
    fee_vnd = Decimal(amount) * fee_pct
    total = _rounded(interest_vnd + fee_vnd, Decimal(1))
    rounded_fee = _rounded(fee_vnd, Decimal(1))
    return (
        annual,
        total,
        PricingEvidence(
            calculation_days=days,
            interest_rate_annual=float(annual),
            fee_rate=float(fee_pct),
            interest_vnd=total - rounded_fee,
            fee_vnd=rounded_fee,
        ),
    )


def _vpbank_gap_reason(alternative: ProductOptionEvaluation, top: ProductOptionEvaluation) -> str:
    """Explain why the closest VPBank option trails the top pick, or what blocks it (6.3)."""
    if not alternative.eligible:
        return (
            f"Phương án VPBank gần nhất ({alternative.ma_san_pham}) đang bị chặn bởi "
            f"điều kiện {alternative.first_rule_id}: {alternative.first_reason}"
        )
    parts: list[str] = []
    if alternative.estimated_cost_vnd is not None and top.estimated_cost_vnd is not None:
        cost_delta = alternative.estimated_cost_vnd - top.estimated_cost_vnd
        if cost_delta:
            relation = "cao hơn" if cost_delta > 0 else "thấp hơn"
            parts.append(f"chi phí ước tính {relation} {fmt_int(abs(cost_delta))} VND")
    if not alternative.timely and top.timely:
        parts.append("giải ngân chậm hơn ngày chi bắt buộc")
    if not alternative.ready and top.ready:
        parts.append("chưa đủ nguồn trả nợ an toàn như phương án dẫn đầu")
    if alternative.residual_deficit_vnd > top.residual_deficit_vnd:
        parts.append("còn thiếu vốn nhiều hơn")
    if not parts:
        parts.append(
            "các chỉ tiêu chính tương đương hoặc phương án dẫn đầu có lịch giải ngân sớm hơn"
        )
    return "So với phương án dẫn đầu: " + "; ".join(parts)


def _vpbank_conditions(
    alternative: ProductOptionEvaluation, top: ProductOptionEvaluation
) -> VPBankConditions:
    conditions = VPBankConditions()
    if not alternative.eligible:
        conditions.blockers.append(
            "Cần đáp ứng " + (alternative.first_reason or "điều kiện sản phẩm")
        )
        return conditions
    if not alternative.ready:
        conditions.blockers.append(alternative.risk_note or "Cần kiểm tra lại khả năng trả nợ.")
    if alternative.residual_deficit_vnd > top.residual_deficit_vnd:
        gap = alternative.residual_deficit_vnd - top.residual_deficit_vnd
        conditions.blockers.append(
            f"Cần bù thêm {fmt_int(gap)} VND phần thiếu hụt so với phương án dẫn đầu."
        )
    if conditions.blockers:
        return conditions

    alt_date, top_date = alternative.earliest_disbursement_date, top.earliest_disbursement_date
    if alt_date and top_date and alt_date < top_date:
        conditions.deadline_from = alt_date
        conditions.deadline_through = (date.fromisoformat(top_date) - timedelta(days=1)).isoformat()

    alt_cost, top_cost = alternative.estimated_cost_vnd, top.estimated_cost_vnd
    if top.ready and alt_cost is not None and top_cost is not None:
        alt_rank, top_rank = _option_rank(alternative), _option_rank(top)
        if alt_rank[:3] == top_rank[:3]:
            # Cost is the fourth key. At the same price, the remaining tie-breaks still apply.
            target = top_cost if alt_rank[4:] < top_rank[4:] else top_cost - 1
            if 0 <= target < alt_cost:
                conditions.cost_reduction_to_rank_first_vnd = alt_cost - target
                conditions.target_cost_vnd = target
    return conditions


def _score_option(
    *,
    amount: int,
    funding_need: int,
    cost_vnd: int | None,
    disbursement_days: int,
    days_remaining: int,
    self_rotate_days: int,
    days_used: int | None,
    tenor_days: int,
) -> ScoreEvidence:
    """Score 0-100 per recommendation-logic.md: coverage, cost, timeliness, tenor weights."""
    if amount <= 0 or funding_need <= 0:
        return ScoreEvidence(total=0, components=[])
    urgent = days_remaining <= 4 and self_rotate_days == 0
    w_cov, w_cost, w_time, w_tenor = (
        (0.30, 0.16, 0.40, 0.14) if urgent else (0.34, 0.36, 0.16, 0.14)
    )
    coverage = min(1.0, amount / funding_need)
    cost_ratio = (cost_vnd or 0) / amount
    cost_score = min(1.0, max(0.0, (0.10 - cost_ratio) / 0.10))
    timeliness = 1.0 if disbursement_days <= days_remaining + self_rotate_days else 0.15
    used = days_used if days_used is not None else min(90, tenor_days)
    tenor_score = min(1.0, used / tenor_days) if tenor_days > 0 else 0.0
    score = 100.0 * (
        w_cov * coverage + w_cost * cost_score + w_time * timeliness + w_tenor * tenor_score
    )
    penalty = (
        TENOR_SCORE_PENALTY if tenor_days > 0 and used > TENOR_PENALTY_THRESHOLD * tenor_days else 0
    )
    return ScoreEvidence(
        total=max(0, round(score - penalty)),
        components=[
            ScoreComponent(
                metric="coverage", weight_percent=round(100 * w_cov), points=100 * w_cov * coverage
            ),
            ScoreComponent(
                metric="cost", weight_percent=round(100 * w_cost), points=100 * w_cost * cost_score
            ),
            ScoreComponent(
                metric="speed", weight_percent=round(100 * w_time), points=100 * w_time * timeliness
            ),
            ScoreComponent(
                metric="tenor",
                weight_percent=round(100 * w_tenor),
                points=100 * w_tenor * tenor_score,
            ),
        ],
        tenor_penalty_points=penalty,
    )


def _option_rank(option: ProductOptionEvaluation) -> tuple[Any, ...]:
    return (
        not option.ready,
        not option.timely,
        option.residual_deficit_vnd,
        option.estimated_cost_vnd if option.estimated_cost_vnd is not None else float("inf"),
        option.earliest_disbursement_date or "9999-99-99",
        option.ma_san_pham,
    )
