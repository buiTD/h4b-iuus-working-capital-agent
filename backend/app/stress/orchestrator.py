"""Orchestrate invoice-delay stress tests and auto-adjust recommendations (BR-07)."""

from __future__ import annotations

from pathlib import Path

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis, ProductOptionEvaluation
from app.diagnosis.root_cause import DiagnosisEngine
from app.stress.models import (
    DEFAULT_DELAY_PRESETS,
    AdjustmentSuggestion,
    AffectedRepaymentSource,
    StressComparison,
    StressPresetResponse,
    StressTestResponse,
)

MIN_LOAN_AMOUNT_VND = 50_000_000


class StressTestOrchestrator:
    """Run baseline vs stressed analysis and derive adjustment suggestions."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)
        self._diagnosis = DiagnosisEngine(db_path)

    def run(self, sme_id: str, invoice_id: str, delay_days: int) -> StressTestResponse:
        """Compare baseline and stressed analyses for one delayed invoice."""
        normalized = sme_id.strip()
        if not 1 <= delay_days <= 28:
            raise ValueError("Số ngày chậm phải nằm trong khoảng 1 đến 28")
        baseline = self._engine.analyze(normalized)
        stressed = self._engine.analyze(normalized, scenario=(invoice_id.strip(), delay_days))
        if stressed.scenario is None:
            raise ValueError("Không áp dụng được kịch bản stress-test")

        broken = self._is_repayment_broken(baseline, stressed)
        risk_increased = self._is_risk_increased(baseline, stressed, broken)
        comparison = self._build_comparison(baseline, stressed)
        affected_sources = self._collect_affected_sources(baseline, stressed)
        non_credit_alternatives = (
            self._diagnosis.diagnose(normalized).levers if risk_increased else []
        )
        adjustments = self._suggest_adjustments(baseline, stressed, broken)
        return StressTestResponse(
            sme_id=normalized,
            scenario=stressed.scenario,
            baseline_decision=baseline.decision,
            stressed_decision=stressed.decision,
            baseline_top=baseline.top_option,
            stressed_top=stressed.top_option,
            repayment_broken=broken,
            risk_increased=risk_increased,
            mapping_status=(
                "horizon_exceeded" if stressed.scenario.horizon_exceeded else "verified"
            ),
            comparison=comparison,
            affected_repayment_sources=affected_sources,
            non_credit_alternatives=non_credit_alternatives,
            adjustments=adjustments,
            stressed_analysis=stressed,
        )

    def run_presets(self, sme_id: str, invoice_id: str | None = None) -> StressPresetResponse:
        """Section 8.4: run the default +7/+14/+28-day presets on one invoice."""
        normalized = sme_id.strip()
        selected = invoice_id.strip() if invoice_id else None
        if selected is None:
            candidates = self._engine.analyze(normalized).stress_candidates
            if not candidates:
                raise ValueError("Hồ sơ không có khoản phải thu nào đủ điều kiện stress-test")
            selected = candidates[0].record_id
        results = [self.run(normalized, selected, days) for days in DEFAULT_DELAY_PRESETS]
        return StressPresetResponse(
            sme_id=normalized,
            invoice_id=selected,
            presets=list(DEFAULT_DELAY_PRESETS),
            results=results,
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
                still_in_window = src.record_id in stressed_by_id
                detail = (
                    f"Nguồn trả nợ chính bị dời {scenario.delay_days} ngày "
                    f"({scenario.original_date} → {scenario.revised_date})"
                )
                if not still_in_window:
                    detail += " và bị đẩy ra ngoài cửa sổ trả nợ của phương án nền."
                items.append(
                    AffectedRepaymentSource(
                        record_id=src.record_id,
                        kind=src.kind,
                        original_date=scenario.original_date,
                        revised_date=scenario.revised_date,
                        amount_vnd=src.amount_vnd,
                        impact="delayed" if still_in_window else "dropped",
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
                        detail="Không còn nằm trong nguồn trả nợ của phương án nền sau stress.",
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
                        detail="Giữ nguyên trong cửa sổ thu hồi nợ.",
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
                        impact="delayed",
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
                        detail="Nguồn thu bổ sung được tính vào cửa sổ trả nợ sau dịch chuyển.",
                    )
                )
        return items

    @staticmethod
    def _is_repayment_broken(
        baseline: CaseCashflowAnalysis, stressed: CaseCashflowAnalysis
    ) -> bool:
        """The baseline recommendation no longer repays safely under stress."""
        if baseline.top_option is None or not baseline.top_option.ready:
            return False
        stressed_top = stressed.top_option
        if stressed_top is None or not stressed_top.ready:
            return True
        same = next(
            (
                o
                for o in stressed.ranked_options
                if o.ma_san_pham == baseline.top_option.ma_san_pham
            ),
            None,
        )
        return same is None or not same.ready

    @staticmethod
    def _suggest_adjustments(
        baseline: CaseCashflowAnalysis,
        stressed: CaseCashflowAnalysis,
        broken: bool,
    ) -> list[AdjustmentSuggestion]:
        """Borrow-less first: reduce amount, shorten tenor, deposit, or do-not-borrow."""
        if not broken:
            return [
                AdjustmentSuggestion(
                    action="giu_nguyen",
                    detail=(
                        "Kịch bản chậm trả không làm đứt nguồn trả nợ; "
                        "khuyến nghị hiện tại vẫn an toàn."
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
        if source_total > 0 and fee is not None:
            max_safe = int((source_total - fee) // 1_000_000 * 1_000_000)
            if MIN_LOAN_AMOUNT_VND <= max_safe < base_top.amount_vnd:
                suggestions.append(
                    AdjustmentSuggestion(
                        action="giam_so_tien_vay",
                        detail=(
                            f"Giảm số tiền vay từ {base_top.amount_vnd:,} xuống tối đa "
                            f"{max_safe:,} VND để nguồn thu sau stress vẫn đủ trả gốc + phí."
                        ),
                        suggested_amount_vnd=max_safe,
                        suggested_product=base_top.ma_san_pham,
                    )
                )

        surviving = [o for o in stressed.ranked_options if o.ready]
        if surviving:
            best = surviving[0]
            suggestions.append(
                AdjustmentSuggestion(
                    action="rut_ngan_ky_han",
                    detail=(
                        f"Chuyển sang {best.ma_san_pham} ({best.ten_san_pham}) với nguồn trả "
                        "sớm hơn vẫn đạt dưới kịch bản xấu."
                    ),
                    suggested_amount_vnd=best.amount_vnd,
                    suggested_product=best.ma_san_pham,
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

        if not suggestions or (
            not surviving and all(s.action == "yeu_cau_dat_coc" for s in suggestions)
        ):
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
