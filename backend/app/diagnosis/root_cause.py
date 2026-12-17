"""Deterministic root-cause diagnosis for working-capital gaps (BR-03)."""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from app.cashflow.engine import CashflowAnalysisEngine
from app.config import AS_OF_DATE
from app.db import get_readonly_connection, parse_int
from app.diagnosis.models import DiagnosisFinding, DiagnosisReport, NonCreditLever
from app.diagnosis.pain_codes import assign_pain_codes
from app.mocks.models import Provenance

OUTFLOW_SPIKE_FACTOR = 1.5
EARLY_COLLECTION_DISCOUNT_PCT = 0.02
AP_EXTENSION_DAYS = 14


class DiagnosisEngine:
    """Explain why an SME is short of cash by cross-checking AR/AP, P&L and bank flows."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._cashflow = CashflowAnalysisEngine(db_path)

    def diagnose(self, sme_id: str) -> DiagnosisReport:
        """Build the diagnosis report: findings + proposed non-credit levers."""
        normalized = sme_id.strip()
        flow = self._cashflow.forecast(normalized)
        with get_readonly_connection(self._db_path) as conn:
            ar = _rows(conn, "accounts_receivable", normalized)
            ap = _rows(conn, "accounts_payable", normalized)
            pnl = _rows(conn, "monthly_financials", normalized)
            case_row = conn.execute(
                "SELECT loi_nhuan_gop_pct, chi_phi_van_hanh_tren_doanh_thu, "
                "chi_phi_van_hanh_thang_vnd FROM working_capital_cases WHERE sme_id = ?",
                (normalized,),
            ).fetchone()
            overdue_txn_stats = conn.execute(
                "SELECT COALESCE(SUM(CAST(so_tien_vnd AS INTEGER)), 0), COUNT(*) "
                "FROM bank_transactions WHERE sme_id = ? AND loai = 'rut_von_chu' "
                "AND huong = 'ghi_no'",
                (normalized,),
            ).fetchone()
            unreconciled = self._unreconciled_accounts(conn, normalized)

        findings: list[DiagnosisFinding] = []
        as_of = date.fromisoformat(AS_OF_DATE)

        overdue_ar = [
            r for r in ar if str(r["trang_thai"]) == "qua_han" and parse_int(r["con_lai_vnd"]) > 0
        ]
        overdue_ar_total = sum(parse_int(r["con_lai_vnd"]) for r in overdue_ar)
        if overdue_ar_total > 0:
            findings.append(
                DiagnosisFinding(
                    code="khach_cham_tra",
                    severity=(
                        "critical"
                        if flow.funding_need_26w_vnd > 0
                        and overdue_ar_total >= flow.funding_need_26w_vnd
                        else "warning"
                    ),
                    title="Khách hàng chậm thanh toán",
                    detail=(
                        f"{len(overdue_ar)} hóa đơn quá hạn, tổng còn phải thu "
                        f"{overdue_ar_total:,} VND."
                    ),
                    amount_vnd=overdue_ar_total,
                    evidence={
                        "table": "accounts_receivable",
                        "invoice_ids": [str(r["invoice_id"]) for r in overdue_ar][:10],
                    },
                )
            )

        late_buyers: dict[str, int] = {}
        for r in ar:
            expected = str(r["ngay_thu_du_kien"] or "").strip()
            remaining = parse_int(r["con_lai_vnd"])
            if remaining > 0 and expected and date.fromisoformat(expected) < as_of:
                key = str(r["ten_khach_hang"] or r["customer_id"])
                late_buyers[key] = late_buyers.get(key, 0) + remaining
        if late_buyers and not overdue_ar:
            total = sum(late_buyers.values())
            findings.append(
                DiagnosisFinding(
                    code="khach_cham_tra",
                    severity="warning",
                    title="Khoản thu dự kiến đã quá ngày chốt",
                    detail=(
                        f"{len(late_buyers)} khách hàng có khoản thu dự kiến trước ngày đánh giá, "
                        f"tổng {total:,} VND."
                    ),
                    amount_vnd=total,
                    evidence={"table": "accounts_receivable", "buyers": late_buyers},
                )
            )

        overdue_ap = [
            r for r in ap if str(r["trang_thai"]) == "qua_han" and parse_int(r["con_lai_vnd"]) > 0
        ]
        overdue_ap_total = sum(parse_int(r["con_lai_vnd"]) for r in overdue_ap)
        if overdue_ap_total > 0:
            findings.append(
                DiagnosisFinding(
                    code="no_ncc_qua_han",
                    severity="warning",
                    title="Nợ nhà cung cấp quá hạn",
                    detail=(
                        f"{len(overdue_ap)} khoản phải trả quá hạn, tổng {overdue_ap_total:,} VND "
                        "đang tạo áp lực thanh toán gấp."
                    ),
                    amount_vnd=overdue_ap_total,
                    evidence={
                        "table": "accounts_payable",
                        "bill_ids": [str(r["bill_id"]) for r in overdue_ap][:10],
                    },
                )
            )

        outflows = [w.outflow_vnd for w in flow.weeks]
        median_out = median(outflows) if outflows else 0
        if median_out > 0:
            spikes = [w for w in flow.weeks if w.outflow_vnd > OUTFLOW_SPIKE_FACTOR * median_out]
            if spikes:
                spike_total = sum(w.outflow_vnd - int(median_out) for w in spikes)
                findings.append(
                    DiagnosisFinding(
                        code="nhap_hang_dot_bien",
                        severity="info",
                        title="Đợt chi đột biến (nhập hàng/tồn kho)",
                        detail=(
                            f"{len(spikes)} tuần có chi vượt {OUTFLOW_SPIKE_FACTOR}x mức trung vị "
                            f"({int(median_out):,} VND), vượt trội tổng {spike_total:,} VND."
                        ),
                        amount_vnd=spike_total,
                        evidence={
                            "table": "weekly_cashflow_forecast",
                            "weeks": [w.week for w in spikes],
                        },
                    )
                )

        gross_delta = Decimal(str(case_row["loi_nhuan_gop_pct"] or "0")) - Decimal(
            str(case_row["chi_phi_van_hanh_tren_doanh_thu"] or "0")
        )
        loss_months = [r for r in pnl if parse_int(r["ebitda_vnd"]) < 0]
        if gross_delta < Decimal("-0.005") or loss_months:
            findings.append(
                DiagnosisFinding(
                    code="lo_van_hanh_co_cau",
                    severity="critical",
                    title="Lỗ vận hành mang tính cơ cấu",
                    detail=(
                        f"Biên gộp trừ chi phí vận hành/doanh thu = "
                        f"{float(gross_delta * 100):.2f}%; {len(loss_months)} tháng EBITDA âm. "
                        "Vay thêm có nguy cơ tài trợ cho lỗ vận hành tiếp diễn."
                    ),
                    amount_vnd=sum(-parse_int(r["ebitda_vnd"]) for r in loss_months),
                    evidence={
                        "table": "monthly_financials",
                        "loss_months": [str(r["thang"]) for r in loss_months][:12],
                    },
                )
            )

        withdrawn = parse_int(overdue_txn_stats[0]) if overdue_txn_stats else 0
        if withdrawn > 0:
            findings.append(
                DiagnosisFinding(
                    code="rut_von_chu",
                    severity="info",
                    title="Bút toán rút vốn chủ (kỹ thuật)",
                    detail=(
                        f"Phát hiện {parse_int(overdue_txn_stats[1])} bút toán rút vốn chủ, "
                        f"tổng {withdrawn:,} VND. Đây là khoản bù trừ kỹ thuật (balancing) "
                        "của bộ dữ liệu: được tách khỏi chẩn đoán chi phí vận hành và "
                        "không tính là nguyên nhân gây thiếu tiền."
                    ),
                    amount_vnd=withdrawn,
                    evidence={"table": "bank_transactions", "loai": "rut_von_chu"},
                )
            )

        if unreconciled:
            findings.append(
                DiagnosisFinding(
                    code="giao_dich_khong_khop",
                    severity="warning",
                    title="Sao kê không khớp sổ sách",
                    detail=(
                        f"{len(unreconciled)} tài khoản VND có chênh lệch đối soát; "
                        "cần kiểm tra giao dịch lỗi hoặc hóa đơn chưa khớp trước khi tư vấn."
                    ),
                    evidence={"table": "bank_transactions", "accounts": unreconciled},
                )
            )

        levers = self._propose_levers(ar, ap, flow.funding_need_26w_vnd)

        pain_codes, payroll_urgency, anchor_buyers = assign_pain_codes(
            self._db_path, normalized, funding_need_26w_vnd=flow.funding_need_26w_vnd
        )
        if anchor_buyers > 0:
            findings.append(
                DiagnosisFinding(
                    code="anchor_buyer",
                    severity="info",
                    title="Có anchor buyer",
                    detail=(
                        f"{anchor_buyers} khách hàng là anchor buyer: mở khả năng "
                        "bao thanh toán hoặc tài trợ chuỗi cung ứng (SCF) qua bên mua."
                    ),
                    evidence={"table": "customers", "la_anchor": 1},
                )
            )

        return DiagnosisReport(
            sme_id=normalized,
            funding_need_13w_vnd=flow.funding_need_13w_vnd,
            funding_need_26w_vnd=flow.funding_need_26w_vnd,
            first_negative_week=flow.first_negative_week,
            safety_buffer_vnd=flow.safety_buffer_vnd,
            findings=findings,
            levers=levers,
            pain_codes=pain_codes,
            payroll_urgency=payroll_urgency,
            anchor_buyers=anchor_buyers,
            provenance=Provenance(
                source_system="diagnosis_engine",
                source_tables=[
                    "accounts_receivable",
                    "accounts_payable",
                    "monthly_financials",
                    "bank_transactions",
                    "weekly_cashflow_forecast",
                ],
                record_ids=[normalized],
                query_sme_id=normalized,
            ),
        )

    @staticmethod
    def _unreconciled_accounts(conn: sqlite3.Connection, sme_id: str) -> list[str]:
        """Find VND accounts whose statement does not reconcile to book balance."""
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
                "FROM bank_transactions WHERE account_id = ?",
                (acc["account_id"],),
            ).fetchone()
            expected = parse_int(acc["so_du_dau_ky_vnd"]) + totals[0] - totals[1]
            if expected != parse_int(acc["so_du_so_sach_vnd"]):
                bad.append(str(acc["account_id"]))
        return bad

    @staticmethod
    def _propose_levers(
        ar: list[dict[str, Any]],
        ap: list[dict[str, Any]],
        funding_need: int,
    ) -> list[NonCreditLever]:
        """Propose non-credit levers sized from open AR/AP before any borrowing."""
        levers: list[NonCreditLever] = []
        collectible = sorted(
            (r for r in ar if parse_int(r["con_lai_vnd"]) > 0),
            key=lambda r: -parse_int(r["con_lai_vnd"]),
        )[:5]
        if collectible:
            total = sum(parse_int(r["con_lai_vnd"]) for r in collectible)
            discounted = int(total * (1 - EARLY_COLLECTION_DISCOUNT_PCT))
            levers.append(
                NonCreditLever(
                    lever="thu_som_cong_no",
                    title="Thu sớm công nợ khách hàng",
                    description=(
                        f"Đàm phán thu sớm {len(collectible)} hóa đơn lớn nhất, chiết khấu "
                        f"thanh toán sớm {EARLY_COLLECTION_DISCOUNT_PCT:.0%}; thu về dự kiến "
                        f"{discounted:,} VND."
                    ),
                    potential_amount_vnd=discounted,
                    params={
                        "invoice_ids": [str(r["invoice_id"]) for r in collectible],
                        "discount_pct": EARLY_COLLECTION_DISCOUNT_PCT,
                    },
                )
            )
        extendable = sorted(
            (
                r
                for r in ap
                if str(r["trang_thai"]) == "chua_den_han" and parse_int(r["con_lai_vnd"]) > 0
            ),
            key=lambda r: -parse_int(r["con_lai_vnd"]),
        )[:5]
        if extendable:
            total = sum(parse_int(r["con_lai_vnd"]) for r in extendable)
            levers.append(
                NonCreditLever(
                    lever="dan_no_ncc",
                    title="Đàm phán dãn nợ nhà cung cấp",
                    description=(
                        f"Đề xuất dãn {AP_EXTENSION_DAYS} ngày cho {len(extendable)} khoản "
                        f"phải trả chưa đến hạn, tổng {total:,} VND."
                    ),
                    potential_amount_vnd=total,
                    params={
                        "bill_ids": [str(r["bill_id"]) for r in extendable],
                        "extra_days": AP_EXTENSION_DAYS,
                    },
                )
            )
        if funding_need > 0:
            covered = sum(lev.potential_amount_vnd for lev in levers)
            remaining = max(0, funding_need - covered)
            levers.append(
                NonCreditLever(
                    lever="von_chu",
                    title="Bổ sung vốn chủ sở hữu",
                    description=(
                        "Phần nhu cầu còn lại sau tối ưu phi tín dụng có thể cân đối bằng "
                        f"vốn chủ: {remaining:,} VND."
                    ),
                    potential_amount_vnd=remaining,
                    params={"amount_vnd": remaining},
                )
            )
        return levers


def _rows(conn: sqlite3.Connection, table: str, sme_id: str) -> list[dict[str, Any]]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    if exists is None:
        return []
    rows = conn.execute(f"SELECT * FROM {table} WHERE sme_id = ?", (sme_id,)).fetchall()
    return [dict(r) for r in rows]
