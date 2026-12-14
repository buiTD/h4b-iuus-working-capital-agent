"""Deterministic cash-flow forecast, option pricing, and repayment stress testing."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from app.cashflow.models import (
    CaseCashflowAnalysis,
    CashflowForecast,
    ProductOptionEvaluation,
    RepaymentSource,
    ScenarioResult,
    WeeklyBalance,
)
from app.db import get_readonly_connection, parse_int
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
MIN_LOAN_AMOUNT_VND = 50_000_000
# Dataset conditions from recommendation-logic.md (outside Appendix A / practice set):
# (D11) sized amount >= 50M VND; (D12) days_used <= 1.5x tenor, -25 score if > 1.25x.
TENOR_PENALTY_THRESHOLD = Decimal("1.25")
TENOR_EXCLUSION_THRESHOLD = Decimal("1.5")
TENOR_SCORE_PENALTY = 25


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
            max(MIN_BUFFER_VND, Decimal(14) * Decimal(monthly_opex) / Decimal(30)),
            Decimal(1000),
        )
        gaps: list[list[int]] = []
        for row in negative:
            if gaps and row.week == gaps[-1][-1] + 1:
                gaps[-1].append(row.week)
            else:
                gaps.append([row.week])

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
            provenance=Provenance(
                source_system="reference_cash_position_engine",
                source_tables=["working_capital_cases", "weekly_cashflow_forecast"],
                record_ids=[case.case_id],
                query_sme_id=case.sme_id,
            ),
        )

    def analyze(self, sme_id: str, scenario: tuple[str, int] | None = None) -> CaseCashflowAnalysis:
        """Run full analysis: forecast, stress scenario, option sizing, and VPBank alternative."""
        case = self._rules.load_case(sme_id)
        products = [p for p in self._rules.load_products() if is_product_in_advisory_scope(case, p)]
        with get_readonly_connection(self._db_path) as conn:
            weekly = self._load_weekly(conn, case.sme_id)
            ar = self._load_rows(conn, "accounts_receivable", case.sme_id)
            ap = self._load_rows(conn, "accounts_payable", case.sme_id)
            orders = self._load_rows(conn, "sales_orders", case.sme_id)
            missing = [
                str(r["ten_ho_so"])
                for r in conn.execute(
                    "SELECT ten_ho_so FROM credit_file_items WHERE sme_id = ? AND trang_thai = ?",
                    (case.sme_id, "thieu"),
                ).fetchall()
            ]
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
            scenario_info = ScenarioResult(
                invoice_id=invoice_id,
                delay_days=days,
                original_date=str(selected["ngay_thu_du_kien"]),
                revised_date=revised,
                base_lowest_balance_vnd=baseline.lowest_balance_vnd,
                base_funding_need_vnd=baseline.funding_need_26w_vnd,
            )

        flow = self.forecast(case.sme_id, weekly_override=weekly) if scenario else baseline
        evaluations = [
            self._evaluate_option(
                case, case_extra, p, pricing_rows[p.ma_san_pham], flow, ar, orders
            )
            for p in products
        ]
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

        decision = "defer_and_restructure"
        if flow.funding_need_26w_vnd <= 0:
            decision = "no_action"
        elif not flow.first_negative_week:
            decision = "monitor_buffer"
        elif gross_delta < Decimal("-0.005") and flow.funding_need_26w_vnd > opex:
            decision = "do_not_borrow_structural"
        elif top and top.ready:
            decision = "conditional_financing"

        vpb = [o for o in evaluations if o.nha_cung_cap == "VPBank"]
        alternative: ProductOptionEvaluation | None = None
        if case.pham_vi_tu_van == "thi_truong" and top and top.nha_cung_cap != "VPBank" and vpb:
            alternative = sorted(vpb, key=lambda o: (not o.eligible, _option_rank(o)))[0]
            alternative.reason_gap = _vpbank_gap_reason(alternative, top)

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
            missing_credit_docs=missing,
            stress_candidates=self._stress_candidates(ar, weekly),
            scenario=scenario_info,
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
                f"Số tiền định lượng {amount:,} VND dưới mức tối thiểu 50.000.000 VND"
            )
            row.risk_note = "Nhu cầu quá nhỏ so với sàn khoản vay; ưu tiên phương án phi tín dụng"
            return row

        sources: list[RepaymentSource] = []
        source_total = 0
        payoff: date | None = None
        cost: int | None = None
        annual: Decimal | None = None
        days_used: int | None = None

        for item in repayment_sources(ar, orders, product.nguon_tai_san):
            receipt = date.fromisoformat(item.expected_date)
            days = max(7, (receipt - draw).days)
            if receipt < draw or days > tenor:
                continue
            sources.append(item)
            source_total += item.amount_vnd
            due = draw + timedelta(days=days)
            rate, fee = _price_loan(case, case_extra, product, pricing, amount, days)
            post_pay = [w.balance_vnd for w in flow.weeks if w.end >= due.isoformat()]
            if source_total >= amount + fee and post_pay and min(post_pay) >= fee:
                payoff, cost, annual, days_used = due, fee, rate, days
                break

        if days_used is not None and days_used > TENOR_EXCLUSION_THRESHOLD * tenor:
            row.eligible = False
            row.first_rule_id = "D12"
            row.first_reason = (
                f"Số ngày dùng vốn {days_used} vượt 1,5 lần kỳ hạn tối đa {tenor} ngày"
            )
            row.risk_note = "Kỳ hạn sản phẩm không phù hợp với chu kỳ thu tiền"
            return row

        timely = earliest <= deadline
        residual = max(0, flow.factual_deficit_vnd - amount)
        ready = timely and residual == 0 and payoff is not None
        est_days = min(90, tenor)
        est_annual, est_cost = _price_loan(case, case_extra, product, pricing, amount, est_days)

        if payoff is None:
            sources = sources[:3]
            risk = "Thiếu nguồn hoặc số dư trả nợ sau tất toán"
        elif not timely:
            risk = "Giải ngân trễ"
        elif residual:
            risk = "Chưa phủ đủ đáy thiếu hụt"
        else:
            risk = "Cần xác minh lịch thu và chứng từ trước khi tư vấn"

        row.amount_vnd = amount
        row.residual_deficit_vnd = residual
        row.coverage_ratio = round(amount / flow.funding_need_26w_vnd, 4)
        row.earliest_disbursement_date = earliest.isoformat()
        row.draw_date = draw.isoformat()
        row.deadline_date = deadline.isoformat()
        row.timely = timely
        row.days_used = days_used
        row.annual_rate = float(annual) if annual is not None else None
        row.estimated_cost_vnd = cost if cost is not None else est_cost
        row.payoff_date = payoff.isoformat() if payoff else None
        row.repayment_sources = sources
        row.ready = ready
        row.risk_note = risk
        if est_annual is not None and row.annual_rate is None:
            row.annual_rate = float(est_annual)
        row.score = _score_option(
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
    """Shift one invoice's expected inflow into a later week exactly once (stress test)."""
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


def _price_loan(
    case: CaseProfile,
    case_extra: sqlite3.Row,
    product: FinancingProduct,
    pricing: sqlite3.Row,
    amount: int,
    days: int,
) -> tuple[Decimal, int]:
    if product.nguon_tai_san == "han_muc_hien_huu":
        annual = Decimal(str(case_extra["lai_suat_han_muc_hien_huu"] or "0"))
    else:
        factor = {"1": "0.15", "2": "0.55", "3": "0.85"}.get(str(case.nhom_no_cic), "1")
        weight = min(Decimal(1), Decimal(factor) + Decimal("0.10") * int(case.so_nam_hoat_dong < 3))
        low = Decimal(str(pricing["lai_suat_nam_toi_thieu"] or "0"))
        high = Decimal(str(pricing["lai_suat_nam_toi_da"] or "0"))
        annual = (low + (high - low) * weight).quantize(Decimal("0.0001"))
    fee_pct = Decimal(str(pricing["phi_khoan_vay_pct"] or "0"))
    fee = _rounded(Decimal(amount) * (annual * Decimal(days) / Decimal(365) + fee_pct), Decimal(1))
    return annual, fee


def _vpbank_gap_reason(alternative: ProductOptionEvaluation, top: ProductOptionEvaluation) -> str:
    """Explain why the closest VPBank option trails the top pick, or what blocks it (6.3)."""
    if not alternative.eligible:
        return (
            f"Phương án VPBank gần nhất ({alternative.ma_san_pham}) đang bị chặn bởi "
            f"điều kiện {alternative.first_rule_id}: {alternative.first_reason}"
        )
    parts: list[str] = []
    cost_delta = (alternative.estimated_cost_vnd or 0) - (top.estimated_cost_vnd or 0)
    if cost_delta > 0:
        parts.append(f"chi phí ước tính cao hơn {cost_delta:,} VND")
    elif cost_delta < 0:
        parts.append(f"chi phí ước tính thấp hơn {-cost_delta:,} VND")
    if alternative.score < top.score:
        parts.append(f"điểm xếp hạng thấp hơn ({alternative.score} so với {top.score})")
    if not alternative.timely and top.timely:
        parts.append("giải ngân chậm hơn ngày chi bắt buộc")
    if not alternative.ready and top.ready:
        parts.append("chưa đủ nguồn trả nợ an toàn như phương án dẫn đầu")
    if not parts:
        parts.append("tương đương phương án dẫn đầu; có thể ưu tiên để giữ quan hệ VPBank")
    return "Phương án VPBank gần nhất kém phương án dẫn đầu ở: " + "; ".join(parts)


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
) -> int:
    """Score 0-100 per recommendation-logic.md: coverage, cost, timeliness, tenor weights."""
    if amount <= 0 or funding_need <= 0:
        return 0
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
    if tenor_days > 0 and used > TENOR_PENALTY_THRESHOLD * tenor_days:
        score -= TENOR_SCORE_PENALTY
    return max(0, round(score))


def _option_rank(option: ProductOptionEvaluation) -> tuple[Any, ...]:
    return (
        not option.ready,
        not option.timely,
        option.residual_deficit_vnd,
        option.estimated_cost_vnd if option.estimated_cost_vnd is not None else float("inf"),
        option.earliest_disbursement_date or "9999-99-99",
        option.ma_san_pham,
    )
