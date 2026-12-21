"""Orchestrate invoice-delay stress tests and auto-adjust recommendations (BR-07)."""

from __future__ import annotations

from pathlib import Path

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import (
    CaseCashflowAnalysis,
    CashflowForecast,
    OptimizeRequest,
    ProductOptionEvaluation,
)
from app.diagnosis.root_cause import DiagnosisEngine
from app.formatting import fmt_int
from app.stress.models import (
    DEFAULT_DELAY_PRESETS,
    AdjustmentSuggestion,
    AffectedRepaymentSource,
    RepaymentBreakdown,
    RepaymentStatus,
    RetestAttempt,
    StressComparison,
    StressPresetResponse,
    StressTestResponse,
)

MIN_LOAN_AMOUNT_VND = 50_000_000
MAX_RETEST_ATTEMPTS = 3
NON_BORROWING_DECISIONS = {"no_action", "monitor_buffer", "do_not_borrow_structural"}


class StressTestOrchestrator:
    """Run baseline vs stressed analysis and derive adjustment suggestions."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)
        self._diagnosis = DiagnosisEngine(db_path)

    def run(
        self,
        sme_id: str,
        invoice_id: str,
        delay_days: int,
        *,
        baseline: CaseCashflowAnalysis | None = None,
        non_credit: OptimizeRequest | None = None,
    ) -> StressTestResponse:
        """Compare baseline and stressed analyses for one delayed invoice."""
        normalized = sme_id.strip()
        if not 1 <= delay_days <= 28:
            raise ValueError("Số ngày chậm phải nằm trong khoảng 1 đến 28")
        if baseline is None:
            baseline = self._engine.analyze(normalized, non_credit=non_credit)
        elif baseline.sme_id != normalized or baseline.scenario is not None:
            raise ValueError("Dự báo cơ sở phải thuộc hồ sơ hiện tại")
        stressed = self._engine.analyze(
            normalized, scenario=(invoice_id.strip(), delay_days), non_credit=baseline.non_credit
        )
        if stressed.scenario is None:
            raise ValueError("Không áp dụng được kịch bản stress-test")

        repayment_status = self._repayment_status(baseline, stressed)
        broken = repayment_status == "broken"
        risk_increased = self._is_risk_increased(baseline, stressed, broken)
        comparison = self._build_comparison(baseline, stressed)
        affected_sources = self._collect_affected_sources(baseline, stressed)
        non_credit_alternatives = (
            self._diagnosis.diagnose(normalized).levers if risk_increased else []
        )
        attempts = self._retest_options(stressed) if broken else []
        adjustments = self._suggest_adjustments(baseline, stressed, repayment_status, attempts)
        return StressTestResponse(
            sme_id=normalized,
            scenario=stressed.scenario,
            baseline_decision=baseline.decision,
            stressed_decision=stressed.decision,
            baseline_top=baseline.top_option,
            stressed_top=stressed.top_option,
            repayment_broken=broken,
            repayment_status=repayment_status,
            risk_increased=risk_increased,
            mapping_status=(
                "horizon_exceeded" if stressed.scenario.horizon_exceeded else "verified"
            ),
            comparison=comparison,
            baseline_repayment=self._repayment_breakdown(baseline.forecast, baseline.top_option),
            original_under_stress=self._repayment_breakdown(stressed.forecast, baseline.top_option),
            recalculated_repayment=self._repayment_breakdown(
                stressed.forecast, stressed.top_option
            ),
            affected_repayment_sources=affected_sources,
            non_credit_alternatives=non_credit_alternatives,
            adjustments=adjustments,
            retest_attempts=attempts,
            stressed_analysis=stressed,
        )

    def run_presets(
        self,
        sme_id: str,
        invoice_id: str | None = None,
        *,
        non_credit: OptimizeRequest | None = None,
    ) -> StressPresetResponse:
        """Section 8.4: run the default +7/+14/+28-day presets on one invoice."""
        normalized = sme_id.strip()
        baseline = self._engine.analyze(normalized, non_credit=non_credit)
        selected = invoice_id.strip() if invoice_id else None
        if selected is None:
            candidates = baseline.stress_candidates
            if not candidates:
                raise ValueError("Hồ sơ không có khoản phải thu nào đủ điều kiện stress-test")
            selected = candidates[0].record_id
        results = [
            self.run(normalized, selected, days, baseline=baseline)
            for days in DEFAULT_DELAY_PRESETS
        ]
        return StressPresetResponse(
            sme_id=normalized,
            invoice_id=selected,
            presets=list(DEFAULT_DELAY_PRESETS),
            results=results,
        )

    @staticmethod
    def _repayment_breakdown(
        forecast: CashflowForecast, option: ProductOptionEvaluation | None
    ) -> RepaymentBreakdown | None:
        if option is None:
            return None
        draw, payoff, cost = option.draw_date, option.payoff_date, option.estimated_cost_vnd
        if not draw or not payoff or draw > payoff or cost is None:
            return None
        week = next((w for w in forecast.weeks if w.start <= payoff <= w.end), None)
        if week is None:
            return None
        principal = option.amount_vnd
        return RepaymentBreakdown(
            draw_date=draw,
            payoff_date=payoff,
            week_end=week.end,
            opening_balance_vnd=week.balance_vnd - week.inflow_vnd + week.outflow_vnd,
            inflow_vnd=week.inflow_vnd,
            outflow_vnd=week.outflow_vnd,
            principal_vnd=principal,
            cost_vnd=cost,
            before_payment_vnd=week.balance_vnd + principal,
            after_payment_vnd=week.balance_vnd - cost,
            lowest_after_payment_vnd=min(
                w.balance_vnd - cost for w in forecast.weeks if w.end >= payoff
            ),
            safety_buffer_vnd=forecast.safety_buffer_vnd,
            funding_gap_vnd=max(0, forecast.funding_need_26w_vnd - principal),
        )

    @staticmethod
    def _is_risk_increased(
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
        broken: bool,
    ) -> bool:
        """Return True when stress worsens funding need, lowest balance, or repayment."""
        return (
            broken
            or stressed.forecast.funding_need_26w_vnd > baseline.forecast.funding_need_26w_vnd
            or stressed.forecast.lowest_balance_vnd < baseline.forecast.lowest_balance_vnd
            or (
                baseline.top_option is not None
                and baseline.top_option.ready
                and (stressed.top_option is None or not stressed.top_option.ready)
            )
        )

    @staticmethod
    def _find_matching_option(
        analysis: CaseCashflowAnalysis, ma_san_pham: str
    ) -> ProductOptionEvaluation | None:
        return next(
            (
                o
                for o in analysis.ranked_options + analysis.ineligible_options
                if o.ma_san_pham == ma_san_pham
            ),
            None,
        )

    @staticmethod
    def _build_comparison(
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
    ) -> StressComparison:
        base_repay = (
            sum(s.amount_vnd for s in baseline.top_option.repayment_sources)
            if baseline.top_option
            else 0
        )
        stressed_repay = (
            sum(s.amount_vnd for s in stressed.top_option.repayment_sources)
            if stressed.top_option
            else 0
        )
        return StressComparison(
            baseline_lowest_balance_vnd=baseline.forecast.lowest_balance_vnd,
            stressed_lowest_balance_vnd=stressed.forecast.lowest_balance_vnd,
            lowest_balance_delta_vnd=(
                stressed.forecast.lowest_balance_vnd - baseline.forecast.lowest_balance_vnd
            ),
            baseline_lowest_week=baseline.forecast.lowest_week,
            stressed_lowest_week=stressed.forecast.lowest_week,
            baseline_first_negative_week=baseline.forecast.first_negative_week,
            stressed_first_negative_week=stressed.forecast.first_negative_week,
            baseline_funding_need_13w_vnd=baseline.forecast.funding_need_13w_vnd,
            stressed_funding_need_13w_vnd=stressed.forecast.funding_need_13w_vnd,
            funding_need_13w_delta_vnd=(
                stressed.forecast.funding_need_13w_vnd - baseline.forecast.funding_need_13w_vnd
            ),
            baseline_funding_need_26w_vnd=baseline.forecast.funding_need_26w_vnd,
            stressed_funding_need_26w_vnd=stressed.forecast.funding_need_26w_vnd,
            funding_need_26w_delta_vnd=(
                stressed.forecast.funding_need_26w_vnd - baseline.forecast.funding_need_26w_vnd
            ),
            baseline_top_product=(baseline.top_option.ma_san_pham if baseline.top_option else None),
            stressed_top_product=(stressed.top_option.ma_san_pham if stressed.top_option else None),
            baseline_top_amount_vnd=(
                baseline.top_option.amount_vnd if baseline.top_option else None
            ),
            stressed_top_amount_vnd=(
                stressed.top_option.amount_vnd if stressed.top_option else None
            ),
            baseline_repayment_total_vnd=base_repay,
            stressed_repayment_total_vnd=stressed_repay,
            repayment_total_delta_vnd=stressed_repay - base_repay,
        )

    @classmethod
    def _collect_affected_sources(
        cls,
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
    ) -> list[AffectedRepaymentSource]:
        scenario = stressed.scenario
        assert scenario is not None
        base_sources = baseline.top_option.repayment_sources if baseline.top_option else []
        stressed_same = (
            cls._find_matching_option(stressed, baseline.top_option.ma_san_pham)
            if baseline.top_option is not None
            else None
        )
        stressed_sources = stressed_same.repayment_sources if stressed_same else []
        stressed_by_id = {s.record_id: s for s in stressed_sources}
        base_by_id = {s.record_id: s for s in base_sources}

        items: list[AffectedRepaymentSource] = []
        seen_ids: set[str] = set()

        for src in base_sources:
            seen_ids.add(src.record_id)
            if src.record_id == scenario.invoice_id:
                listed = src.record_id in stressed_by_id
                detail = (
                    f"Khoản thu dời {scenario.delay_days} ngày "
                    f"({scenario.original_date} → {scenario.revised_date})."
                )
                if scenario.horizon_exceeded:
                    detail += " Ngày thu mới nằm ngoài 26 tuần dự báo."
                elif not listed:
                    detail += (
                        " Khoản thu vẫn nằm trong dự báo, hiện không xuất hiện trong danh sách"
                        " khoản thu dùng để minh họa phương án tính lại."
                    )
                items.append(
                    AffectedRepaymentSource(
                        record_id=src.record_id,
                        kind=src.kind,
                        original_date=scenario.original_date,
                        revised_date=scenario.revised_date,
                        amount_vnd=src.amount_vnd,
                        impact="dropped" if scenario.horizon_exceeded else "delayed",
                        detail=detail,
                    )
                )
            elif src.record_id not in stressed_by_id:
                items.append(
                    AffectedRepaymentSource(
                        record_id=src.record_id,
                        kind=src.kind,
                        original_date=src.expected_date,
                        amount_vnd=src.amount_vnd,
                        impact="dropped",
                        detail="Không còn được liệt kê riêng trong phương án tính lại.",
                    )
                )
            else:
                items.append(
                    AffectedRepaymentSource(
                        record_id=src.record_id,
                        kind=src.kind,
                        original_date=src.expected_date,
                        revised_date=stressed_by_id[src.record_id].expected_date,
                        amount_vnd=src.amount_vnd,
                        impact="retained",
                        detail="Vẫn được liệt kê trong phương án tính lại.",
                    )
                )

        if scenario.invoice_id not in seen_ids:
            cand = next(
                (c for c in baseline.stress_candidates if c.record_id == scenario.invoice_id),
                None,
            )
            if cand is not None:
                items.insert(
                    0,
                    AffectedRepaymentSource(
                        record_id=cand.record_id,
                        kind=cand.kind,
                        original_date=scenario.original_date,
                        revised_date=scenario.revised_date,
                        amount_vnd=cand.amount_vnd,
                        impact="dropped" if scenario.horizon_exceeded else "delayed",
                        detail=(
                            f"Khoản thu ứng viên bị dời {scenario.delay_days} ngày "
                            f"({scenario.original_date} → {scenario.revised_date})."
                        ),
                    ),
                )

        for src in stressed_sources:
            if src.record_id not in base_by_id and src.record_id not in seen_ids:
                items.append(
                    AffectedRepaymentSource(
                        record_id=src.record_id,
                        kind=src.kind,
                        original_date=src.expected_date,
                        revised_date=src.expected_date,
                        amount_vnd=src.amount_vnd,
                        impact="added",
                        detail="Khoản thu được liệt kê thêm trong phương án tính lại.",
                    )
                )
        return items

    @staticmethod
    def _repayment_status(
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
    ) -> RepaymentStatus:
        if stressed.deferred_payables or (stressed.scenario and stressed.scenario.horizon_exceeded):
            return "insufficient_evidence"
        if baseline.decision in NON_BORROWING_DECISIONS:
            return "not_applicable"
        if baseline.top_option is None or not baseline.top_option.ready:
            return "no_baseline_plan"
        if StressTestOrchestrator._is_repayment_broken(baseline, stressed):
            return "broken"
        return "safe"

    @staticmethod
    def _is_repayment_broken(
        baseline: CaseCashflowAnalysis, stressed: CaseCashflowAnalysis
    ) -> bool:
        """The baseline recommendation no longer repays safely under stress."""
        original = baseline.top_option
        if original is None or not original.ready:
            return False
        if stressed.decision in NON_BORROWING_DECISIONS:
            return True
        same = next(
            (o for o in stressed.ranked_options if o.ma_san_pham == original.ma_san_pham),
            None,
        )
        if same is None or not same.ready:
            return True
        if original.amount_vnd < stressed.forecast.funding_need_26w_vnd:
            return True
        draw, payoff, cost = original.draw_date, original.payoff_date, original.estimated_cost_vnd
        if not draw or not payoff or cost is None:
            return True
        # Check the original draw and payoff, even when re-sizing the product is feasible.
        if same.payoff_date is None or same.payoff_date > payoff:
            return True
        return any(
            week.balance_vnd
            + (original.amount_vnd if week.end >= draw else 0)
            - (original.amount_vnd + cost if week.end >= payoff else 0)
            < 0
            for week in stressed.forecast.weeks
        )

    @staticmethod
    def _retest_options(stressed: CaseCashflowAnalysis) -> list[RetestAttempt]:
        """Check at most three ranked plans already recalculated on the shifted cash flows."""
        if stressed.decision in NON_BORROWING_DECISIONS:
            return []
        attempts = []
        for option in stressed.ranked_options[:MAX_RETEST_ATTEMPTS]:
            attempts.append(
                RetestAttempt(
                    product_id=option.ma_san_pham,
                    amount_vnd=option.amount_vnd,
                    payoff_date=option.payoff_date,
                    feasible=option.ready,
                    reason=option.risk_note,
                    repayment_source_ids=[source.record_id for source in option.repayment_sources],
                )
            )
            if option.ready:
                break
        return attempts

    @staticmethod
    def _suggest_adjustments(
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
        repayment_status: RepaymentStatus,
        attempts: list[RetestAttempt] | None = None,
    ) -> list[AdjustmentSuggestion]:
        """Borrow-less first: reduce amount, shorten tenor, deposit, or do-not-borrow."""
        if repayment_status == "insufficient_evidence":
            return [
                AdjustmentSuggestion(
                    action="khong_nen_vay",
                    detail="Khoản thu nằm ngoài 26 tuần. Cần bổ sung dự báo và xác minh nguồn trả.",
                )
            ]
        if repayment_status in {"no_baseline_plan", "not_applicable"}:
            detail = (
                "Hồ sơ gốc chưa có phương án vay khả thi. Xem phương án phi tín dụng."
                if repayment_status == "no_baseline_plan"
                else "Hồ sơ gốc không khuyến nghị vay. Xem tác động đến nhu cầu vốn."
            )
            return [AdjustmentSuggestion(action="khong_nen_vay", detail=detail)]
        if repayment_status == "safe":
            return [
                AdjustmentSuggestion(
                    action="giu_nguyen",
                    detail=(
                        "Phương án gốc vẫn đáp ứng mô phỏng theo tuần. "
                        "RM cần xác minh thứ tự thu và chi trước khi tư vấn."
                    ),
                )
            ]

        suggestions: list[AdjustmentSuggestion] = []
        base_top = baseline.top_option
        assert base_top is not None  # guaranteed by _is_repayment_broken

        stressed_same = next(
            (
                o
                for o in stressed.ranked_options + stressed.ineligible_options
                if o.ma_san_pham == base_top.ma_san_pham
            ),
            None,
        )
        source_total = (
            sum(s.amount_vnd for s in stressed_same.repayment_sources)
            if stressed_same is not None
            else 0
        )
        fee = stressed_same.estimated_cost_vnd if stressed_same else None
        if (
            stressed_same is not None
            and stressed_same.repayment_basis == "named_receipts"
            and source_total > 0
            and fee is not None
        ):
            max_safe = int((source_total - fee) // 1_000_000 * 1_000_000)
            if MIN_LOAN_AMOUNT_VND <= max_safe < base_top.amount_vnd:
                suggestions.append(
                    AdjustmentSuggestion(
                        action="giam_so_tien_vay",
                        detail=(
                            f"Giảm số tiền vay từ {fmt_int(base_top.amount_vnd)} xuống tối đa "
                            f"{fmt_int(max_safe)} VND theo các khoản thu đã xác định. "
                            "Cần xác nhận nguồn bù phần thiếu và chạy lại trước khi tư vấn."
                        ),
                        suggested_amount_vnd=max_safe,
                        suggested_product=base_top.ma_san_pham,
                    )
                )

        checked = attempts
        if checked is None:
            checked = StressTestOrchestrator._retest_options(stressed)
        best = next((attempt for attempt in checked if attempt.feasible), None)
        if best:
            same_product = best.product_id == base_top.ma_san_pham
            suggestions.append(
                AdjustmentSuggestion(
                    action="dieu_chinh_phuong_an" if same_product else "doi_phuong_an",
                    detail=(
                        "Giữ sản phẩm hiện tại và tính lại số tiền, thời điểm giải ngân "
                        "và tất toán theo dòng tiền mới. Phương án tính lại đạt kiểm tra theo tuần."
                        if same_product
                        else "Sản phẩm thay thế đạt kiểm tra theo tuần với điều khoản tính lại."
                    ),
                    suggested_amount_vnd=best.amount_vnd,
                    suggested_product=best.product_id,
                )
            )

        if base_top.repayment_sources:
            suggestions.append(
                AdjustmentSuggestion(
                    action="yeu_cau_dat_coc",
                    detail=(
                        "Yêu cầu khách mua đặt cọc trước hoặc ký quỹ một phần khoản thu "
                        "để giảm phụ thuộc vào hóa đơn bị chậm."
                    ),
                )
            )

        if best is None:
            suggestions.append(
                AdjustmentSuggestion(
                    action="khong_nen_vay",
                    detail=(
                        "Không còn phương án nào tự trả được nợ dưới kịch bản xấu; "
                        "khuyến nghị hoãn vay cho đến khi có nguồn trả chắc chắn hơn."
                    ),
                )
            )
        return suggestions
