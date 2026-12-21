"""Verify the four submission cases and the supplementary SME1339 case."""

from __future__ import annotations

import pytest
from _real_data import SKIP_DB_REASON, locate_real_db

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import OptimizeLeverRequest, OptimizeRequest
from app.stress.orchestrator import StressTestOrchestrator

REAL_DB_PATH = locate_real_db()
pytestmark = pytest.mark.skipif(REAL_DB_PATH is None, reason=SKIP_DB_REASON)


@pytest.fixture(scope="module")
def engine() -> CashflowAnalysisEngine:
    assert REAL_DB_PATH is not None
    return CashflowAnalysisEngine(REAL_DB_PATH)


def test_sme0009_extended_profitable_ready_mb_wc(engine: CashflowAnalysisEngine) -> None:
    """BRD 9.1: inventory build-up; P-MB-WC ready ~5.306bn/124d, VPBank alt P-VPB-REV."""
    result = engine.analyze("SME0009")
    assert result.decision == "conditional_financing"
    assert result.decision_branch is not None
    assert result.decision_branch.branch == "4b"
    assert result.decision_branch.subgroup == "recover_slowly"
    top = result.top_option
    assert top is not None
    assert top.ma_san_pham == "P-MB-WC"
    assert top.ready is True
    assert top.amount_vnd == 5_306_000_000
    assert top.days_used == 124
    assert abs((top.estimated_cost_vnd or 0) - 229_200_000) < 500_000
    assert top.score == 75
    alt = result.vpbank_alternative
    assert alt is not None
    assert alt.ma_san_pham == "P-VPB-REV"
    assert alt.amount_vnd == top.amount_vnd
    cost_delta = (alt.estimated_cost_vnd or 0) - (top.estimated_cost_vnd or 0)
    assert abs(cost_delta - 33_000_000) < 500_000
    conditions = alt.improvement_conditions
    assert conditions is not None
    assert conditions.cost_reduction_to_rank_first_vnd == cost_delta
    assert conditions.target_cost_vnd == top.estimated_cost_vnd
    assert conditions.deadline_from == "2026-12-11"
    assert conditions.deadline_through == "2026-12-12"
    assert "Tờ khai thuế 12 tháng gần nhất" in result.missing_credit_docs


def test_sme0009_late_receipt_requires_resizing_the_same_product() -> None:
    assert REAL_DB_PATH is not None
    result = StressTestOrchestrator(REAL_DB_PATH).run("SME0009", "AR-SME0009-0055", 14)
    original, recalculated = result.original_under_stress, result.recalculated_repayment
    assert result.repayment_status == "broken"
    assert original is not None and original.funding_gap_vnd == 729_000_000
    assert recalculated is not None and recalculated.principal_vnd == 6_035_000_000
    assert recalculated.after_payment_vnd == 1_462_120_455
    assert recalculated.lowest_after_payment_vnd >= recalculated.safety_buffer_vnd
    assert result.stressed_top is not None and result.stressed_top.ready
    assert {item.action for item in result.adjustments} == {
        "dieu_chinh_phuong_an",
        "yeu_cau_dat_coc",
    }


def test_sme0009_owner_funds_resize_options_and_stress(engine: CashflowAnalysisEngine) -> None:
    plan = OptimizeRequest(levers=[OptimizeLeverRequest(lever="von_chu", amount_vnd=500_000_000)])
    adjusted = engine.analyze("SME0009", non_credit=plan)
    assert adjusted.forecast.funding_need_26w_vnd == 4_806_000_000
    assert adjusted.top_option and adjusted.top_option.amount_vnd == 4_806_000_000
    assert REAL_DB_PATH is not None
    delayed = StressTestOrchestrator(REAL_DB_PATH).run(
        "SME0009", "AR-SME0009-0055", 14, baseline=adjusted
    )
    assert delayed.comparison.baseline_funding_need_26w_vnd == 4_806_000_000
    assert delayed.comparison.stressed_funding_need_26w_vnd == 5_535_000_000
    assert delayed.stressed_analysis.non_credit == plan

    covered = engine.analyze(
        "SME0009",
        non_credit=OptimizeRequest(
            levers=[OptimizeLeverRequest(lever="von_chu", amount_vnd=6_000_000_000)]
        ),
    )
    assert covered.decision == "no_action"
    assert covered.top_option is None


def test_sme1091_short_gap_vpbank_fact_ready(engine: CashflowAnalysisEngine) -> None:
    """BRD 9.1: VPBank-scope case; P-VPB-FACT ready ~4.035bn/54d, score 81."""
    result = engine.analyze("SME1091")
    assert result.decision == "conditional_financing"
    assert result.decision_branch is not None
    assert result.decision_branch.branch == "3"
    top = result.top_option
    assert top is not None
    assert top.ma_san_pham == "P-VPB-FACT"
    assert top.ready is True
    assert top.amount_vnd == 4_035_000_000
    assert top.days_used == 54
    assert abs((top.estimated_cost_vnd or 0) - 97_900_000) < 200_000
    assert top.score == 81
    assert result.vpbank_alternative is None  # top is already VPBank
    assert "Giấy chứng nhận đăng ký doanh nghiệp" in result.missing_credit_docs


def test_sme0007_structural_loss_blocked_despite_eligibility(
    engine: CashflowAnalysisEngine,
) -> None:
    """BRD 9.1 / UC-04: 6/14 eligible + full documents, still do_not_borrow_structural."""
    result = engine.analyze("SME0007")
    assert result.decision == "do_not_borrow_structural"
    assert result.decision_branch is not None
    assert result.decision_branch.branch == "4a"
    assert len(result.ranked_options) == 6
    assert result.missing_credit_docs == []
    gate = result.structural_gate
    assert gate is not None
    assert gate.gate_met is True
    assert gate.ebitda_negative_months == 12
    assert gate.ebitda_corroborates is True
    assert gate.rm_review_required is False
    top = result.top_option
    assert top is not None  # products remain visible as "bank would still lend"
    assert top.ready is False


def test_sme1305_household_defer_when_cost_exceeds_recovery(
    engine: CashflowAnalysisEngine,
) -> None:
    """BRD 9.1: P-VPB-HKD cost exceeds min post-recovery balance -> defer_and_restructure."""
    result = engine.analyze("SME1305")
    assert result.decision == "defer_and_restructure"
    assert result.decision_branch is not None
    assert result.decision_branch.branch == "4b"
    assert result.decision_branch.subgroup == "dip_deeper"
    top = result.top_option
    assert top is not None
    assert top.ma_san_pham == "P-VPB-HKD"
    assert top.amount_vnd == 1_533_000_000
    assert top.days_used == 124
    assert abs((top.estimated_cost_vnd or 0) - 77_800_000) < 200_000
    assert top.ready is False
    # D11: P-VPB-LIMIT unused 40.6m is below the 50m floor.
    limit = next(o for o in result.ineligible_options if o.ma_san_pham == "P-VPB-LIMIT")
    assert limit.first_rule_id == "D11"
    assert result.screening_counts is not None
    assert result.screening_counts.appendix_a_passed == 3
    assert result.screening_counts.sizing_passed == 2
    assert result.screening_counts.repayment_ready == 0
    checklist = {c.ma_ho_so: c for c in result.checklist}
    assert checklist["to_khai_thue"].missing is True
    assert checklist["to_khai_thue"].source == "customer_supplied"
    assert checklist["sao_ke"].source == "bank_retrieved"
    assert checklist["bctc"].missing is False


def test_sme1339_household_missing_bctc_ready_via_einvoice_overdraft(
    engine: CashflowAnalysisEngine,
) -> None:
    """BRD 9.1: bctc=thieu household regression; ready via P-VPB-OD-HDDT 279m/58d."""
    result = engine.analyze("SME1339")
    assert result.decision == "conditional_financing"
    assert result.decision_branch is not None
    assert result.decision_branch.branch == "3"
    top = result.top_option
    assert top is not None
    assert top.ma_san_pham == "P-VPB-OD-HDDT"
    assert top.ready is True
    assert top.amount_vnd == 279_000_000
    assert top.days_used == 58
    checklist = {c.ma_ho_so: c for c in result.checklist}
    assert checklist["bctc"].missing is True
    assert checklist["bctc"].source == "customer_supplied"
    assert checklist["sao_ke"].missing is True
    assert checklist["sao_ke"].source == "bank_retrieved"


def test_buffer_only_profiles_monitor_not_new_loan(engine: CashflowAnalysisEngine) -> None:
    """BRD 8.2: SME0119/SME0293 breach only the buffer -> monitor/small limit draw."""
    for sme_id in ("SME0119", "SME0293"):
        result = engine.analyze(sme_id)
        assert result.decision == "monitor_buffer"
        assert result.forecast.factual_deficit_vnd == 0
        assert result.decision_branch is not None
        assert result.decision_branch.branch == "3"
        assert result.decision_branch.monitoring_only is True
        top = result.top_option
        assert top is not None
        assert top.ma_san_pham == "P-EXIST"  # small existing-limit draw, no new long loan
