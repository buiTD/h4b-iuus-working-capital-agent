"""Tests for root-cause diagnosis and non-credit optimization (Khoi 1)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.diagnosis.non_credit import NonCreditOptimizer
from app.diagnosis.root_cause import DiagnosisEngine


def test_diagnose_finds_overdue_ar_ap_and_outflow_spikes(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    report = DiagnosisEngine(synthetic_db_path).diagnose("SME_TRADING")

    codes = {f.code for f in report.findings}
    assert "khach_cham_tra" in codes  # AR-T-2 qua_han 200M
    assert "no_ncc_qua_han" in codes  # AP-T-2 qua_han 150M
    assert "nhap_hang_dot_bien" in codes  # week 1 & 2 outflow spikes
    assert "lo_van_hanh_co_cau" not in codes  # gross delta +0.08, no loss months
    assert report.funding_need_26w_vnd == 368_000_000

    levers = {lev.lever: lev for lev in report.levers}
    assert "thu_som_cong_no" in levers
    assert "AR-T-1" in levers["thu_som_cong_no"].params["invoice_ids"]
    assert "dan_no_ncc" in levers
    assert "AP-T-1" in levers["dan_no_ncc"].params["bill_ids"]
    assert "von_chu" in levers


def test_optimize_early_collection_removes_funding_need(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    optimizer = NonCreditOptimizer(synthetic_db_path)

    from app.diagnosis.models import OptimizeLeverRequest, OptimizeRequest

    result = optimizer.optimize(
        "SME_TRADING",
        OptimizeRequest(
            levers=[
                OptimizeLeverRequest(
                    lever="thu_som_cong_no", invoice_ids=["AR-T-1"], discount_pct=0.02
                )
            ]
        ),
    )
    assert result.funding_need_before_26w_vnd == 368_000_000
    # 882M collected in week 1 keeps every week above the safety buffer.
    assert result.funding_need_after_26w_vnd == 0
    assert result.reduction_vnd == 368_000_000
    assert result.applied_levers


def test_optimize_owner_capital_and_ap_extension(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    optimizer = NonCreditOptimizer(synthetic_db_path)

    from app.diagnosis.models import OptimizeLeverRequest, OptimizeRequest

    result = optimizer.optimize(
        "SME_TRADING",
        OptimizeRequest(
            levers=[
                OptimizeLeverRequest(lever="von_chu", amount_vnd=200_000_000),
                OptimizeLeverRequest(lever="dan_no_ncc", bill_ids=["AP-T-1"], extra_days=14),
            ]
        ),
    )
    assert result.funding_need_after_26w_vnd < result.funding_need_before_26w_vnd
    assert len(result.applied_levers) == 2


def test_diagnosis_endpoints_enforce_consent(client: TestClient, synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)

    assert client.get("/api/v1/diagnosis/SME_TRADING").status_code == 403
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["core_banking"]})
    assert client.get("/api/v1/diagnosis/SME_TRADING").status_code == 403
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["e_invoice"]})

    r = client.get("/api/v1/diagnosis/SME_TRADING")
    assert r.status_code == 200
    assert r.json()["funding_need_26w_vnd"] == 368_000_000

    r_opt = client.post(
        "/api/v1/diagnosis/SME_TRADING/optimize",
        json={"levers": [{"lever": "thu_som_cong_no", "invoice_ids": ["AR-T-1"]}]},
    )
    assert r_opt.status_code == 200
    assert r_opt.json()["funding_need_after_26w_vnd"] == 0

    bad = client.post(
        "/api/v1/diagnosis/SME_TRADING/optimize",
        json={"levers": [{"lever": "thu_som_cong_no", "invoice_ids": ["AR-T-999"]}]},
    )
    assert bad.status_code == 422


@pytest.mark.parametrize(
    "levers",
    [
        [{"lever": "thu_som_cong_no", "invoice_ids": ["AR-T-1", "AR-T-1"]}],
        [
            {"lever": "thu_som_cong_no", "invoice_ids": ["AR-T-1"]},
            {"lever": "thu_som_cong_no", "invoice_ids": [" AR-T-1 "]},
        ],
        [{"lever": "dan_no_ncc", "bill_ids": ["AP-T-1", "AP-T-1"]}],
    ],
)
def test_simulation_rejects_duplicate_sources(
    client: TestClient, synthetic_db_path: Path, levers: list[dict]
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})
    response = client.post("/api/v1/diagnosis/SME_TRADING/optimize", json={"levers": levers})
    assert response.status_code == 422
    assert "Trùng" in response.json()["detail"]


def test_discount_in_same_week_can_increase_funding_need(
    client: TestClient, synthetic_db_path: Path
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})
    response = client.post(
        "/api/v1/diagnosis/SME_TRADING/optimize",
        json={"levers": [{"lever": "thu_som_cong_no", "invoice_ids": ["AR-T-2"]}]},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["delta_vnd"] == 4_000_000
    assert result["direction"] == "increased"
    assert result["reduction_vnd"] == 0


def test_deferred_payable_outside_forecast_is_still_an_obligation(
    client: TestClient,
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    with sqlite3.connect(synthetic_db_path) as conn:
        end = conn.execute(
            "SELECT ngay_ket_thuc FROM weekly_cashflow_forecast WHERE sme_id=? AND tuan=?",
            ("SME_TRADING", "26"),
        ).fetchone()[0]
        conn.execute(
            "UPDATE accounts_payable SET han_thanh_toan=?, con_lai_vnd=? WHERE bill_id=?",
            (end, "100000000", "AP-T-1"),
        )
    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})
    response = client.post(
        "/api/v1/diagnosis/SME_TRADING/optimize",
        json={"levers": [{"lever": "dan_no_ncc", "bill_ids": ["AP-T-1"], "extra_days": 14}]},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["payables_after_horizon"][0]["bill_id"] == "AP-T-1"
    assert result["payables_after_horizon"][0]["amount_vnd"] == 100_000_000
    assert result["forecast_after"]["weeks"][-1]["outflow_vnd"] == 100_000_000
