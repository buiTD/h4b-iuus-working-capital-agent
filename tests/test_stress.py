"""Tests for stress-test orchestration and automatic adjustment suggestions (Khoi 2)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.cashflow.models import ProductOptionEvaluation, RepaymentSource
from app.stress.orchestrator import StressTestOrchestrator


def _grant_all(client: TestClient, sme_id: str) -> None:
    client.post(
        "/api/v1/consent",
        json={"sme_id": sme_id, "scopes": ["core_banking", "cic", "e_invoice"]},
    )


def test_stress_orchestrator_keeps_safe_recommendation(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orch = StressTestOrchestrator(synthetic_db_path)
    result = orch.run("SME_TRADING", "AR-T-1", 1)

    assert result.scenario.invoice_id == "AR-T-1"
    assert result.scenario.revised_date == "2026-12-23"
    assert result.repayment_status == "safe"
    assert result.repayment_broken is False
    assert result.adjustments[0].action == "giu_nguyen"
    assert result.stressed_analysis.forecast.weeks[2].inflow_vnd == 1_200_000_000


def test_stress_endpoint_validates_input(client: TestClient, synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)

    assert (
        client.post(
            "/api/v1/stress-test/SME_TRADING",
            json={"invoice_id": "AR-T-1", "delay_days": 14},
        ).status_code
        == 403
    )
    _grant_all(client, "SME_TRADING")

    ok = client.post(
        "/api/v1/stress-test/SME_TRADING",
        json={"invoice_id": "AR-T-1", "delay_days": 14},
    )
    assert ok.status_code == 200
    assert ok.json()["repayment_status"] == "broken"
    assert ok.json()["stressed_top"]["ready"] is True
    assert 1 <= len(ok.json()["retest_attempts"]) <= 3
    checks = ok.json()
    for name in ("baseline_repayment", "original_under_stress", "recalculated_repayment"):
        row = checks[name]
        assert row["before_payment_vnd"] == (
            row["opening_balance_vnd"]
            + row["inflow_vnd"]
            - row["outflow_vnd"]
            + row["principal_vnd"]
        )
        assert row["after_payment_vnd"] == (
            row["before_payment_vnd"] - row["principal_vnd"] - row["cost_vnd"]
        )

    bad_invoice = client.post(
        "/api/v1/stress-test/SME_TRADING",
        json={"invoice_id": "AR-T-999", "delay_days": 14},
    )
    assert bad_invoice.status_code == 422

    bad_days = client.post(
        "/api/v1/stress-test/SME_TRADING",
        json={"invoice_id": "AR-T-1", "delay_days": 45},
    )
    assert bad_days.status_code == 422


def _option(
    ma: str,
    *,
    ready: bool,
    amount: int = 200_000_000,
    source_total: int = 900_000_000,
    fee: int = 1_000_000,
) -> ProductOptionEvaluation:
    return ProductOptionEvaluation(
        ma_san_pham=ma,
        nha_cung_cap="VPBank",
        ten_san_pham=ma,
        nhom="vay_von_luu_dong",
        co_so_lai_suat="minh_hoa",
        eligible=True,
        first_reason="",
        amount_vnd=amount,
        estimated_cost_vnd=fee,
        repayment_basis="named_receipts",
        ready=ready,
        risk_note="",
        repayment_sources=(
            [
                RepaymentSource(
                    record_id="AR-X",
                    kind="accounts_receivable",
                    expected_date="2027-01-05",
                    amount_vnd=source_total,
                )
            ]
            if source_total
            else []
        ),
    )


def test_broken_repayment_triggers_borrow_less_suggestion(synthetic_db_path: Path) -> None:
    """When stress breaks the top option, suggest reduced amount or safer product."""
    _seed_full_26_weeks(synthetic_db_path)
    orch = StressTestOrchestrator(synthetic_db_path)
    baseline = orch._engine.analyze("SME_TRADING")
    stressed = orch._engine.analyze("SME_TRADING", scenario=("AR-T-1", 14))

    # Fabricate the broken state: baseline top ready, stressed same product not ready.
    baseline.top_option = _option("P-EXIST", ready=True)
    stressed.ranked_options = [
        _option("P-EXIST", ready=False, source_total=190_000_000),
        _option("P-VPB-REV", ready=True, amount=180_000_000),
    ]
    stressed.top_option = stressed.ranked_options[1]

    assert orch._is_repayment_broken(baseline, stressed) is True
    actions = [s.action for s in orch._suggest_adjustments(baseline, stressed, "broken")]
    assert "giam_so_tien_vay" in actions
    assert "doi_phuong_an" in actions
    assert "yeu_cau_dat_coc" in actions


def test_cashflow_recovery_retest_does_not_cap_loan_by_named_receipts(
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orch = StressTestOrchestrator(synthetic_db_path)
    baseline = orch._engine.analyze("SME_TRADING")
    stressed = orch._engine.analyze("SME_TRADING", scenario=("AR-T-1", 14))
    baseline.top_option = _option("P-EXIST", ready=True)
    updated = _option("P-EXIST", ready=True, amount=300_000_000, source_total=190_000_000)
    updated.repayment_basis = "cashflow_recovery"
    stressed.top_option = updated
    stressed.ranked_options = [updated]

    actions = [item.action for item in orch._suggest_adjustments(baseline, stressed, "broken")]
    assert actions == ["dieu_chinh_phuong_an", "yeu_cau_dat_coc"]


def test_broken_repayment_without_survivor_recommends_no_borrow(
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orch = StressTestOrchestrator(synthetic_db_path)
    baseline = orch._engine.analyze("SME_TRADING")
    stressed = orch._engine.analyze("SME_TRADING", scenario=("AR-T-1", 14))

    baseline.top_option = _option("P-EXIST", ready=True)
    stressed.ranked_options = [_option("P-EXIST", ready=False, source_total=0, fee=1_000_000)]
    stressed.top_option = None

    actions = [s.action for s in orch._suggest_adjustments(baseline, stressed, "broken")]
    assert "khong_nen_vay" in actions


def test_stress_response_includes_comparison_affected_sources_and_non_credit(
    synthetic_db_path: Path,
) -> None:
    """T-10 stress run computes before/after delta, affected sources, and non-credit levers."""
    _seed_full_26_weeks(synthetic_db_path)
    orch = StressTestOrchestrator(synthetic_db_path)
    result = orch.run("SME_TRADING", "AR-T-1", 28)

    assert result.comparison is not None
    assert result.comparison.lowest_balance_delta_vnd == (
        result.comparison.stressed_lowest_balance_vnd
        - result.comparison.baseline_lowest_balance_vnd
    )
    assert result.comparison.funding_need_26w_delta_vnd == (
        result.comparison.stressed_funding_need_26w_vnd
        - result.comparison.baseline_funding_need_26w_vnd
    )
    assert any(s.record_id == "AR-T-1" for s in result.affected_repayment_sources)
    if result.risk_increased:
        assert len(result.non_credit_alternatives) > 0
    else:
        assert result.non_credit_alternatives == []


def test_stress_beyond_horizon_blocks_ready_even_for_ranked_products(
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    with sqlite3.connect(synthetic_db_path) as conn:
        end = conn.execute(
            "SELECT ngay_ket_thuc FROM weekly_cashflow_forecast WHERE sme_id=? AND tuan=?",
            ("SME_TRADING", "26"),
        ).fetchone()[0]
        conn.execute(
            "UPDATE accounts_receivable SET ngay_thu_du_kien=? WHERE invoice_id=?",
            (end, "AR-T-1"),
        )
        conn.execute(
            "UPDATE weekly_cashflow_forecast SET thu_ky_vong_vnd=? WHERE sme_id=? AND tuan=?",
            ("1200000000", "SME_TRADING", "26"),
        )
    result = StressTestOrchestrator(synthetic_db_path).run("SME_TRADING", "AR-T-1", 14)
    assert result.mapping_status == "horizon_exceeded"
    assert result.repayment_status == "insufficient_evidence"
    assert result.stressed_decision == "insufficient_evidence"
    assert all(not option.ready for option in result.stressed_analysis.ranked_options)
    assert all(adjustment.action != "giu_nguyen" for adjustment in result.adjustments)
    assert result.stressed_analysis.forecast.weeks[-1].inflow_vnd == 300_000_000


def test_stress_without_a_feasible_baseline_does_not_claim_safety(
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    with sqlite3.connect(synthetic_db_path) as conn:
        conn.execute("UPDATE financing_products SET so_ngay_giai_ngan = '100'")
    result = StressTestOrchestrator(synthetic_db_path).run("SME_TRADING", "AR-T-1", 14)
    assert result.repayment_status == "no_baseline_plan"
    assert result.repayment_broken is False
    assert all(adjustment.action != "giu_nguyen" for adjustment in result.adjustments)
