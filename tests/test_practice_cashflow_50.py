"""Verification against all 50 practice cases in practice_set/practice_t1_cashflow.csv."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from _real_data import SKIP_PRACTICE_REASON, locate_practice_csv, locate_real_db

from app.cashflow.engine import CashflowAnalysisEngine


def _locate_practice_assets() -> tuple[Path, Path] | None:
    db_path = locate_real_db()
    csv_path = locate_practice_csv("practice_t1_cashflow.csv", db_path)
    if db_path is None or csv_path is None:
        return None
    return db_path, csv_path


ASSETS = _locate_practice_assets()

pytestmark = pytest.mark.skipif(ASSETS is None, reason=SKIP_PRACTICE_REASON)


def test_matches_all_50_practice_cashflow_profiles() -> None:
    assert ASSETS is not None
    db_path, csv_path = ASSETS
    engine = CashflowAnalysisEngine(db_path)

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 50
    mismatches: list[tuple[str, tuple[int, int, int | None], tuple[int, int, int | None]]] = []
    for row in rows:
        case_id = row["case_id"].strip()
        expected = (
            int(row["so_du_thap_nhat_vnd"]),
            int(row["tuan_so_du_thap_nhat"]),
            int(row["tuan_am_dau_tien"]) if row["tuan_am_dau_tien"].strip() else None,
        )
        flow = engine.forecast(case_id)
        actual = (flow.lowest_balance_vnd, flow.lowest_week, flow.first_negative_week)
        if actual != expected:
            mismatches.append((case_id, expected, actual))

    assert mismatches == []
