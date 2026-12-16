"""BR-02 / Section 8.2: unit tests for the 13w vs 14-26w decision-matrix classifier."""

from __future__ import annotations

from app.cashflow.decision_matrix import classify_decision_branch
from app.cashflow.models import CashflowForecast, WeeklyBalance
from app.mocks.models import Provenance

PROV = Provenance(
    source_system="test",
    source_tables=["weekly_cashflow_forecast"],
    record_ids=["T"],
    query_sme_id="T",
)
BUFFER = 200_000_000


def _flow(
    balances: list[int],
    *,
    need_13: int,
    need_26: int,
) -> CashflowForecast:
    weeks = [
        WeeklyBalance(
            week=i + 1,
            start="2026-12-03",
            end="2026-12-09",
            inflow_vnd=0,
            outflow_vnd=0,
            balance_vnd=b,
        )
        for i, b in enumerate(balances)
    ]
    low = min(weeks, key=lambda w: w.balance_vnd)
    return CashflowForecast(
        sme_id="T",
        opening_balance_vnd=balances[0],
        weeks=weeks,
        lowest_balance_vnd=low.balance_vnd,
        lowest_week=low.week,
        first_negative_week=next((w.week for w in weeks if w.balance_vnd < 0), None),
        negative_week_gaps=[],
        safety_buffer_vnd=BUFFER,
        factual_deficit_vnd=max(0, -low.balance_vnd),
        funding_need_13w_vnd=need_13,
        funding_need_26w_vnd=need_26,
        buffer_breach_weeks=[w.week for w in weeks if w.balance_vnd < BUFFER],
        recovers_above_buffer_after_13w=all(w.balance_vnd >= BUFFER for w in weeks[13:]),
        provenance=PROV,
    )


def test_branch_1_no_need() -> None:
    flow = _flow([BUFFER + 1] * 26, need_13=0, need_26=0)
    branch = classify_decision_branch(flow, structural_gate_met=False)
    assert branch.branch == "1"
    assert "Không vay" in branch.action
    assert branch.tenor_band_days is None


def test_branch_2_delayed_gap() -> None:
    balances = [BUFFER + 1] * 13 + [BUFFER - 1] + [BUFFER + 1] * 12
    flow = _flow(balances, need_13=0, need_26=1_000_000)
    branch = classify_decision_branch(flow, structural_gate_met=False)
    assert branch.branch == "2"
    assert "Chưa vay ngay" in branch.action


def test_branch_3_short_gap() -> None:
    balances = [-50_000_000] * 4 + [BUFFER + 1] * 22
    flow = _flow(balances, need_13=250_000_000, need_26=250_000_000)
    branch = classify_decision_branch(flow, structural_gate_met=False)
    assert branch.branch == "3"
    assert branch.tenor_band_days == (45, 180)
    assert branch.monitoring_only is False


def test_branch_3_buffer_only_breach_is_monitoring() -> None:
    balances = [BUFFER - 10] + [BUFFER + 1] * 25
    flow = _flow(balances, need_13=11_000_000, need_26=11_000_000)
    assert flow.factual_deficit_vnd == 0
    branch = classify_decision_branch(flow, structural_gate_met=False)
    assert branch.branch == "3"
    assert branch.monitoring_only is True
    assert "theo dõi" in branch.action


def test_branch_4a_structural_loss() -> None:
    balances = [-100_000_000] * 26
    flow = _flow(balances, need_13=400_000_000, need_26=500_000_000)
    branch = classify_decision_branch(flow, structural_gate_met=True)
    assert branch.branch == "4a"
    assert "do_not_borrow_structural" in branch.action


def test_branch_4b_recover_slowly_vs_dip_deeper() -> None:
    recovering = [-50_000_000] * 13 + [BUFFER - 1] * 12 + [BUFFER + 10]
    flow = _flow(recovering, need_13=300_000_000, need_26=300_000_000)
    branch = classify_decision_branch(flow, structural_gate_met=False)
    assert branch.branch == "4b"
    assert branch.subgroup == "recover_slowly"
    assert branch.tenor_band_days == (270, 365)

    deeper = [BUFFER - 1] * 13 + [-500_000_000] * 13
    flow_deep = _flow(deeper, need_13=1_000_000, need_26=700_000_000)
    branch_deep = classify_decision_branch(flow_deep, structural_gate_met=False)
    assert branch_deep.branch == "4b"
    assert branch_deep.subgroup == "dip_deeper"
    assert "mùa vụ" in branch_deep.action
