"""Verification against all 50 practice cases in practice_set/practice_t1_cashflow.csv."""

from __future__ import annotations

import csv
import os
from pathlib import Path

import pytest

from app.cashflow.engine import CashflowAnalysisEngine

DATA_ROOT = Path(__file__).resolve().parents[2] / "ai-working-capital-financing"
DEFAULT_REAL_DB = DATA_ROOT / "data" / "working_capital.sqlite"
DEFAULT_PRACTICE_CSV = DATA_ROOT / "practice_set" / "practice_t1_cashflow.csv"


def _locate_practice_assets() -> tuple[Path, Path] | None:
    env_db = os.environ.get("H4B_REAL_DATA_DB", "").strip()
    db_path = Path(env_db).expanduser().resolve() if env_db else DEFAULT_REAL_DB
    csv_candidates = [DEFAULT_PRACTICE_CSV]
    if env_db:
        sibling_csv = db_path.parent.parent / "practice_set" / "practice_t1_cashflow.csv"
        csv_candidates.insert(0, sibling_csv)
    csv_path = next((p for p in csv_candidates if p.exists()), None)
    if not db_path.exists() or csv_path is None:
        return None
    return db_path, csv_path


ASSETS = _locate_practice_assets()

pytestmark = pytest.mark.skipif(
    ASSETS is None,
    reason="Real working_capital.sqlite or practice_t1_cashflow.csv not present locally.",
)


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
