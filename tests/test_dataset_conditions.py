"""Regression tests for safety-buffer funding need and dataset conditions D11/D12."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from app.cashflow.engine import CashflowAnalysisEngine, _score_option


def _seed_custom_26_weeks(db_path: Path, weekly_net: list[int]) -> None:
    """Seed weeks 2-26 for SME_TRADING with custom net flows (week 1 already seeded)."""
    conn = sqlite3.connect(db_path)
    try:
        rows = []
        start = date(2026, 12, 3)
        for idx, net in enumerate(weekly_net):
            k = idx + 2
            w_start = start + timedelta(days=7 * (k - 1))
            w_end = w_start + timedelta(days=6)
            inflow = max(0, net)
            outflow = max(0, -net)
            rows.append(
                (
                    "SME_TRADING",
                    str(k),
                    "13_tuan_dau" if k <= 13 else "tuan_14_den_26",
                    w_start.isoformat(),
                    w_end.isoformat(),
                    "0",
                    str(inflow),
                    str(outflow),
                    "0",
                )
            )
        conn.executemany(
            "INSERT INTO weekly_cashflow_forecast VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
        )
        conn.commit()
    finally:
        conn.close()


def test_buffer_funding_need_without_negative_week_still_offers_options(
    synthetic_db_path: Path,
) -> None:
    """Balance stays positive but below safety buffer -> funding need, monitor_buffer."""
    # Week 1 ends at 550M; net -20M/week for 25 weeks -> lowest 50M, need 168M.
    _seed_custom_26_weeks(synthetic_db_path, [-20_000_000] * 25)
    engine = CashflowAnalysisEngine(synthetic_db_path)
    flow = engine.forecast("SME_TRADING")

    assert flow.first_negative_week is None
    assert flow.lowest_balance_vnd == 50_000_000
    assert flow.lowest_balance_vnd < flow.safety_buffer_vnd
    assert flow.funding_need_26w_vnd == 168_000_000

    result = engine.analyze("SME_TRADING")
    assert result.decision == "monitor_buffer"
    assert result.top_option is not None
    p_exist = next(o for o in result.ranked_options if o.ma_san_pham == "P-EXIST")
    assert p_exist.amount_vnd == 168_000_000
    assert p_exist.score > 0


def test_dataset_rule_d11_excludes_amount_below_50_million(synthetic_db_path: Path) -> None:
    """Funding need of 18M (< 50M floor) excludes every option with rule id D11."""
    # Net -350M over weeks 2-26 -> lowest 200M, need = ceil(217.778M - 200M) = 18M.
    _seed_custom_26_weeks(synthetic_db_path, [-14_000_000] * 25)
    engine = CashflowAnalysisEngine(synthetic_db_path)
    flow = engine.forecast("SME_TRADING")
    assert flow.funding_need_26w_vnd == 18_000_000

    result = engine.analyze("SME_TRADING")
    assert result.decision == "monitor_buffer"
    assert result.ranked_options == []
    assert result.ineligible_options
    d11_codes = {o.ma_san_pham for o in result.ineligible_options if o.first_rule_id == "D11"}
    # Products passing Appendix A (P-EXIST, P-TCB-OD, P-VPB-REV...) fall through to D11.
    assert "P-EXIST" in d11_codes
    assert "P-VPB-REV" in d11_codes


def test_dataset_rule_d12_tenor_penalty_and_exclusion_in_scoring() -> None:
    """Days used above 1.25x tenor deducts 25 points; scoring stays within 0-100."""
    base = _score_option(
        amount=200_000_000,
        funding_need=200_000_000,
        cost_vnd=2_000_000,
        disbursement_days=2,
        days_remaining=20,
        self_rotate_days=0,
        days_used=30,
        tenor_days=60,
    )
    at_threshold = _score_option(
        amount=200_000_000,
        funding_need=200_000_000,
        cost_vnd=2_000_000,
        disbursement_days=2,
        days_remaining=20,
        self_rotate_days=0,
        days_used=75,  # == 1.25 x 60 -> no penalty yet
        tenor_days=60,
    )
    penalized = _score_option(
        amount=200_000_000,
        funding_need=200_000_000,
        cost_vnd=2_000_000,
        disbursement_days=2,
        days_remaining=20,
        self_rotate_days=0,
        days_used=76,  # > 1.25 x 60
        tenor_days=60,
    )
    assert base.total == 89
    assert at_threshold.total == 96  # tenor score saturates at 1.0, no penalty
    assert penalized.total == 71  # 96 - 25 penalty
    assert 0 <= penalized.total < base.total <= 100


def test_score_urgent_weights_apply_when_deadline_within_4_days() -> None:
    """Urgent profile (deadline <= 4 days, no self-rotation) shifts weight to timeliness."""
    timely = _score_option(
        amount=100_000_000,
        funding_need=100_000_000,
        cost_vnd=1_000_000,
        disbursement_days=1,
        days_remaining=3,
        self_rotate_days=0,
        days_used=14,
        tenor_days=90,
    )
    late = _score_option(
        amount=100_000_000,
        funding_need=100_000_000,
        cost_vnd=1_000_000,
        disbursement_days=10,
        days_remaining=3,
        self_rotate_days=0,
        days_used=14,
        tenor_days=90,
    )
    assert timely.total > late.total
    # 40% weight on timeliness gap (1.0 vs 0.15) -> 34 points difference.
    assert timely.total - late.total == 34
