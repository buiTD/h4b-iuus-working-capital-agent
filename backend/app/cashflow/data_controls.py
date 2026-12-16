"""Section 8.6: per-case Data Contract controls for figures reaching advice."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.cashflow.models import DataControlSummary
from app.config import AS_OF_DATE
from app.db import get_readonly_connection, parse_int


def compute_data_controls(db_path: Path, sme_id: str) -> DataControlSummary:
    """Run the five mandatory data controls for one case.

    1. Safe parsing: empty critical-payment / harvest dates are reported missing.
    2. USD accounts are excluded from VND cash and VND reconciliation.
    3. rut_von_chu entries are balancing entries, separated from opex diagnosis.
    4. VND statements reconcile only successful VND transactions before as-of.
    5. Overdue AR/AP are flagged as cash-flow risks (no double counting here).
    """
    normalized = sme_id.strip()
    with get_readonly_connection(db_path) as conn:
        usd = conn.execute(
            "SELECT COUNT(*) FROM bank_accounts WHERE sme_id = ? AND loai_tien = 'USD'",
            (normalized,),
        ).fetchone()[0]
        case_row = conn.execute(
            "SELECT ngay_chi_trong_yeu, ngay_thu_vu_du_kien FROM working_capital_cases "
            "WHERE sme_id = ?",
            (normalized,),
        ).fetchone()
        unreconciled = _unreconciled_vnd_accounts(conn, normalized)
        vnd_total = conn.execute(
            "SELECT COUNT(*) FROM bank_accounts WHERE sme_id = ? AND loai_tien = 'VND'",
            (normalized,),
        ).fetchone()[0]
        rut = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(CAST(so_tien_vnd AS INTEGER)), 0) "
            "FROM bank_transactions WHERE sme_id = ? AND loai = 'rut_von_chu'",
            (normalized,),
        ).fetchone()
        overdue_ar = conn.execute(
            "SELECT COUNT(*) FROM accounts_receivable WHERE sme_id = ? "
            "AND trang_thai = 'qua_han' AND CAST(con_lai_vnd AS INTEGER) > 0",
            (normalized,),
        ).fetchone()[0]
        overdue_ap = conn.execute(
            "SELECT COUNT(*) FROM accounts_payable WHERE sme_id = ? "
            "AND trang_thai = 'qua_han' AND CAST(con_lai_vnd AS INTEGER) > 0",
            (normalized,),
        ).fetchone()[0]

    return DataControlSummary(
        usd_accounts_excluded=int(usd),
        vnd_accounts_reconciled=int(vnd_total) - len(unreconciled),
        vnd_accounts_unreconciled=unreconciled,
        rut_von_chu_entries=int(rut[0]),
        rut_von_chu_total_vnd=int(rut[1]),
        missing_critical_payment_date=not str(case_row["ngay_chi_trong_yeu"] or "").strip()
        if case_row
        else True,
        missing_harvest_date=not str(case_row["ngay_thu_vu_du_kien"] or "").strip()
        if case_row
        else True,
        overdue_ar_count=int(overdue_ar),
        overdue_ap_count=int(overdue_ap),
    )


def _unreconciled_vnd_accounts(conn: sqlite3.Connection, sme_id: str) -> list[str]:
    """Control 4: reconcile VND accounts (successful txns before as-of date)."""
    bad: list[str] = []
    accounts = conn.execute(
        "SELECT account_id, so_du_dau_ky_vnd, so_du_so_sach_vnd FROM bank_accounts "
        "WHERE sme_id = ? AND loai_tien = 'VND'",
        (sme_id,),
    ).fetchall()
    for acc in accounts:
        totals = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN huong = 'ghi_co' "
            "THEN CAST(so_tien_vnd AS INTEGER) ELSE 0 END), 0), "
            "COALESCE(SUM(CASE WHEN huong = 'ghi_no' "
            "THEN CAST(so_tien_vnd AS INTEGER) ELSE 0 END), 0) "
            "FROM bank_transactions WHERE account_id = ? "
            "AND trang_thai = 'thanh_cong' AND ngay < ?",
            (acc["account_id"], AS_OF_DATE),
        ).fetchone()
        expected = parse_int(acc["so_du_dau_ky_vnd"]) + totals[0] - totals[1]
        if expected != parse_int(acc["so_du_so_sach_vnd"]):
            bad.append(str(acc["account_id"]))
    return bad
