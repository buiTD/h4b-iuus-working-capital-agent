"""Section 8.6 Data Contract: reconciliation, USD exclusion, rut_von_chu separation."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from app.cashflow.data_controls import compute_data_controls

DATA_ROOT = Path(__file__).resolve().parents[2] / "ai-working-capital-financing"
DEFAULT_REAL_DB = DATA_ROOT / "data" / "working_capital.sqlite"


def _locate_real_db() -> Path | None:
    env_db = os.environ.get("H4B_REAL_DATA_DB", "").strip()
    db_path = Path(env_db).expanduser().resolve() if env_db else DEFAULT_REAL_DB
    return db_path if db_path.exists() else None


REAL_DB_PATH = _locate_real_db()
pytestmark = pytest.mark.skipif(
    REAL_DB_PATH is None,
    reason="Real working_capital.sqlite dataset is not present locally (e.g., in GitHub CI).",
)
AS_OF = "2026-12-03"


def test_all_vnd_accounts_reconcile_1350() -> None:
    """BRD O1: 1,350/1,350 VND statement reconciliation under the Control-4 filter."""
    assert REAL_DB_PATH is not None
    conn = sqlite3.connect(REAL_DB_PATH)
    try:
        rows = conn.execute(
            """
            SELECT a.account_id, a.so_du_dau_ky_vnd, a.so_du_so_sach_vnd,
              COALESCE(SUM(CASE WHEN t.huong = 'ghi_co'
                THEN CAST(t.so_tien_vnd AS INTEGER) ELSE 0 END), 0),
              COALESCE(SUM(CASE WHEN t.huong = 'ghi_no'
                THEN CAST(t.so_tien_vnd AS INTEGER) ELSE 0 END), 0)
            FROM bank_accounts a
            LEFT JOIN bank_transactions t
              ON t.account_id = a.account_id
             AND t.trang_thai = 'thanh_cong' AND t.ngay < ?
            WHERE a.loai_tien = 'VND'
            GROUP BY a.account_id
            """,
            (AS_OF,),
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1350
    bad = [r for r in rows if int(r[1] or 0) + r[3] - r[4] != int(r[2] or 0)]
    assert bad == []


def test_data_controls_exclude_usd_and_balance_entries() -> None:
    """Controls 2-3: USD accounts excluded; rut_von_chu reported as balancing."""
    assert REAL_DB_PATH is not None
    conn = sqlite3.connect(REAL_DB_PATH)
    try:
        usd_sme = conn.execute(
            "SELECT sme_id FROM bank_accounts WHERE loai_tien = 'USD' LIMIT 1"
        ).fetchone()[0]
        rut_sme = conn.execute(
            "SELECT sme_id FROM bank_transactions WHERE loai = 'rut_von_chu' LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()

    usd_controls = compute_data_controls(REAL_DB_PATH, usd_sme)
    assert usd_controls.usd_accounts_excluded >= 1

    rut_controls = compute_data_controls(REAL_DB_PATH, rut_sme)
    assert rut_controls.rut_von_chu_entries >= 1
    assert rut_controls.rut_von_chu_total_vnd > 0


def test_data_controls_reconcile_per_case() -> None:
    assert REAL_DB_PATH is not None
    controls = compute_data_controls(REAL_DB_PATH, "SME0001")
    assert controls.vnd_accounts_unreconciled == []
    assert controls.vnd_accounts_reconciled >= 1


def test_dataset_totals_match_brd() -> None:
    """BRD evidence: 85 USD accounts, 260 rut_von_chu entries, 115 payroll-day-5."""
    assert REAL_DB_PATH is not None
    conn = sqlite3.connect(REAL_DB_PATH)
    try:
        usd = conn.execute("SELECT COUNT(*) FROM bank_accounts WHERE loai_tien = 'USD'").fetchone()[
            0
        ]
        rut = conn.execute(
            "SELECT COUNT(*) FROM bank_transactions WHERE loai = 'rut_von_chu'"
        ).fetchone()[0]
        payroll5 = conn.execute(
            "SELECT COUNT(DISTINCT sme_id) FROM recurring_expenses "
            "WHERE loai = 'luong' AND ngay_trong_thang = '5'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert usd == 85
    assert rut == 260
    assert payroll5 == 115
