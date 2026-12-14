"""Orchestrate invoice-delay stress tests and auto-adjust recommendations (BR-07)."""

from __future__ import annotations

from pathlib import Path

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis
from app.stress.models import AdjustmentSuggestion, StressTestResponse

MIN_LOAN_AMOUNT_VND = 50_000_000


class StressTestOrchestrator:
    """Run baseline vs stressed analysis and derive adjustment suggestions."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)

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
        adjustments = self._suggest_adjustments(baseline, stressed, broken)
        return StressTestResponse(
            sme_id=normalized,
            scenario=stressed.scenario,
            baseline_decision=baseline.decision,
            stressed_decision=stressed.decision,
            baseline_top=baseline.top_option,
            stressed_top=stressed.top_option,
            repayment_broken=broken,
            adjustments=adjustments,
            stressed_analysis=stressed,
        )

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
