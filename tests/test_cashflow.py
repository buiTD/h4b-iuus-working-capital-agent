"""Unit and API tests for the 26-week cash-flow engine, option evaluation, and stress test."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cashflow.engine import CashflowAnalysisEngine


def _seed_full_26_weeks(db_path: Path) -> None:
    """Extend SME_TRADING fixture from 1 week to 26 weeks with a week-2 deficit."""
    conn = sqlite3.connect(db_path)
    try:
        rows = []
        start = date(2026, 12, 3)
        for k in range(2, 27):
            w_start = start + timedelta(days=7 * (k - 1))
            w_end = w_start + timedelta(days=6)
            if k == 2:
                inflow, outflow = 100_000_000, 800_000_000
            elif k == 3:
                inflow, outflow = 1_200_000_000, 200_000_000
            else:
                inflow, outflow = 300_000_000, 200_000_000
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


def test_forecast_rejects_incomplete_26_week_horizon(synthetic_db_path: Path) -> None:
    engine = CashflowAnalysisEngine(synthetic_db_path)
    with pytest.raises(ValueError, match="26 tuần"):
        engine.forecast("SME_TRADING")


def test_forecast_matches_reference_cash_position_and_buffer(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    engine = CashflowAnalysisEngine(synthetic_db_path)
    flow = engine.forecast("SME_TRADING")

    assert flow.opening_balance_vnd == 650_000_000
    assert flow.weeks[0].balance_vnd == 550_000_000
    assert flow.weeks[1].balance_vnd == -150_000_000
    assert flow.first_negative_week == 2
    assert flow.lowest_balance_vnd == -150_000_000
    assert flow.lowest_week == 2
    assert flow.factual_deficit_vnd == 150_000_000
    assert flow.safety_buffer_vnd == 217_778_000
    assert flow.funding_need_13w_vnd == 368_000_000
    assert flow.funding_need_26w_vnd == 368_000_000


def test_analyze_ranks_options_with_traceable_repayment_sources(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    engine = CashflowAnalysisEngine(synthetic_db_path)
    result = engine.analyze("SME_TRADING")

    assert result.decision == "conditional_financing"
    assert result.top_option is not None
    assert result.top_option.ready is True
    assert result.top_option.ma_san_pham == "P-VPB-REV"
    assert result.top_option.amount_vnd == 368_000_000
    assert result.top_option.coverage_band == "shortlist"
    assert result.top_option.repayment_sources
    assert all(s.record_id.startswith("AR-T-") for s in result.top_option.repayment_sources)
    # P-EXIST only covers 200m / 368m = 54% (< 70% shortlist): per BRD 8.5 it is a
    # partial candidate and can no longer be the unconditional top recommendation.
    p_exist = next(o for o in result.ranked_options if o.ma_san_pham == "P-EXIST")
    assert p_exist.amount_vnd == 200_000_000
    assert p_exist.coverage_band == "partial"
    assert p_exist.ready is False
    assert result.vpbank_alternative is None  # top is already a VPBank product
    assert result.scenario is None


def test_stress_test_shifts_invoice_once_and_validates_input(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    engine = CashflowAnalysisEngine(synthetic_db_path)
    result = engine.analyze("SME_TRADING", scenario=("AR-T-1", 14))

    assert result.scenario is not None
    assert result.scenario.invoice_id == "AR-T-1"
    assert result.scenario.original_date == "2026-12-22"
    assert result.scenario.revised_date == "2027-01-05"
    assert len(result.forecast.weeks) == 26

    with pytest.raises(ValueError, match="stress_candidates"):
        engine.analyze("SME_TRADING", scenario=("AR-T-1", 0))
    with pytest.raises(ValueError, match="stress_candidates"):
        engine.analyze("SME_TRADING", scenario=("AR-T-999", 14))


def test_cashflow_endpoints_enforce_consent_and_validate_stress_params(
    client: TestClient, synthetic_db_path: Path
) -> None:
    _seed_full_26_weeks(synthetic_db_path)

    assert client.get("/api/v1/cashflow/forecast/SME_TRADING").status_code == 403
    assert client.get("/api/v1/cashflow/analyze/SME_TRADING").status_code == 403

    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["core_banking"]})
    r_forecast = client.get("/api/v1/cashflow/forecast/SME_TRADING")
    assert r_forecast.status_code == 200
    assert r_forecast.json()["funding_need_26w_vnd"] == 368_000_000

    # Analyze/evaluate also require CIC consent to check Appendix A rules.
    assert client.get("/api/v1/cashflow/analyze/SME_TRADING").status_code == 403
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["cic"]})

    # Analyze reads AR/AP data, so e-invoice consent is mandatory as well.
    assert client.get("/api/v1/cashflow/analyze/SME_TRADING").status_code == 403
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["e_invoice"]})

    r_analyze = client.get("/api/v1/cashflow/analyze/SME_TRADING")
    assert r_analyze.status_code == 200
    assert r_analyze.json()["decision"] == "conditional_financing"

    r_eval = client.get("/api/v1/cashflow/evaluate/SME_TRADING?invoice_id=AR-T-1&delay_days=14")
    assert r_eval.status_code == 200
    assert r_eval.json()["scenario"]["delay_days"] == 14

    assert client.get("/api/v1/cashflow/analyze/SME_TRADING?invoice_id=AR-T-1").status_code == 422
    assert (
        client.get(
            "/api/v1/cashflow/analyze/SME_TRADING?invoice_id=AR-T-1&delay_days=45"
        ).status_code
        == 422
    )
