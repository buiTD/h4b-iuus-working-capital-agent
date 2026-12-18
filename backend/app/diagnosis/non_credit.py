"""Non-credit optimization: simulate early collection, AP extension, owner capital (BR-04)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.cashflow.engine import CashflowAnalysisEngine
from app.db import get_readonly_connection, parse_int
from app.diagnosis.models import DeferredPayable, OptimizeRequest, OptimizeResponse
from app.mocks.models import Provenance


def _week_index_for_date(weekly: list[dict[str, Any]], day: str) -> int | None:
    """Return the index of the forecast week containing `day` (YYYY-MM-DD)."""
    for idx, row in enumerate(weekly):
        if str(row["ngay_bat_dau"]) <= day <= str(row["ngay_ket_thuc"]):
            return idx
    return None


class NonCreditOptimizer:
    """Re-run the 26-week forecast after applying selected non-credit levers."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)

    def optimize(self, sme_id: str, request: OptimizeRequest) -> OptimizeResponse:
        """Apply levers to the weekly series and recompute funding needs."""
        normalized = sme_id.strip()
        baseline = self._engine.forecast(normalized)
        with get_readonly_connection(self._db_path) as conn:
            weekly = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM weekly_cashflow_forecast WHERE sme_id = ? "
                    "ORDER BY CAST(tuan AS INTEGER)",
                    (normalized,),
                ).fetchall()
            ]
            ar = {
                str(r["invoice_id"]): dict(r)
                for r in conn.execute(
                    "SELECT * FROM accounts_receivable WHERE sme_id = ?", (normalized,)
                ).fetchall()
            }
            ap = {
                str(r["bill_id"]): dict(r)
                for r in conn.execute(
                    "SELECT * FROM accounts_payable WHERE sme_id = ?", (normalized,)
                ).fetchall()
            }

        opening = baseline.opening_balance_vnd
        applied: list[str] = []
        payables_after_horizon: list[DeferredPayable] = []
        original_inflows = [parse_int(row["thu_ky_vong_vnd"]) for row in weekly]
        original_outflows = [parse_int(row["chi_ky_vong_vnd"]) for row in weekly]
        used_invoices: set[str] = set()
        used_bills: set[str] = set()

        for lever in request.levers:
            if lever.lever == "thu_som_cong_no":
                ids = self._claim_ids(lever.invoice_ids, used_invoices, "hóa đơn")
                applied += self._apply_early_collection(
                    weekly, ar, ids, lever.discount_pct, original_inflows
                )
            elif lever.lever == "dan_no_ncc":
                ids = self._claim_ids(lever.bill_ids, used_bills, "khoản phải trả")
                applied += self._apply_ap_extension(
                    weekly, ap, ids, lever.extra_days, original_outflows, payables_after_horizon
                )
            elif lever.lever == "von_chu":
                if lever.amount_vnd <= 0:
                    raise ValueError("Đòn bẩy vốn chủ cần amount_vnd > 0")
                opening += lever.amount_vnd
                applied.append(f"Bổ sung vốn chủ {lever.amount_vnd:,} VND vào số dư đầu kỳ")

        after = self._engine.forecast(normalized, weekly_override=weekly, opening_override=opening)
        delta = after.funding_need_26w_vnd - baseline.funding_need_26w_vnd
        return OptimizeResponse(
            sme_id=normalized,
            funding_need_before_13w_vnd=baseline.funding_need_13w_vnd,
            funding_need_before_26w_vnd=baseline.funding_need_26w_vnd,
            funding_need_after_13w_vnd=after.funding_need_13w_vnd,
            funding_need_after_26w_vnd=after.funding_need_26w_vnd,
            reduction_vnd=max(0, -delta),
            delta_vnd=delta,
            direction="increased" if delta > 0 else "decreased" if delta < 0 else "unchanged",
            payables_after_horizon=payables_after_horizon,
            applied_levers=applied,
            forecast_after=after,
            provenance=Provenance(
                source_system="non_credit_optimizer",
                source_tables=[
                    "weekly_cashflow_forecast",
                    "accounts_receivable",
                    "accounts_payable",
                ],
                record_ids=[normalized],
                query_sme_id=normalized,
            ),
        )

    @staticmethod
    def _claim_ids(ids: list[str], used: set[str], record_type: str) -> list[str]:
        normalized = [record_id.strip() for record_id in ids]
        for record_id in normalized:
            if record_id in used:
                raise ValueError(f"Trùng {record_type} {record_id} trong kịch bản")
            used.add(record_id)
        return normalized

    @staticmethod
    def _apply_early_collection(
        weekly: list[dict[str, Any]],
        ar: dict[str, dict[str, Any]],
        invoice_ids: list[str],
        discount_pct: float,
        original_inflows: list[int],
    ) -> list[str]:
        """Move selected receivables into week 1, discounted by the early-payment rate."""
        if not invoice_ids:
            raise ValueError("Đòn bẩy thu sớm công nợ cần ít nhất một invoice_id")
        applied: list[str] = []
        for invoice_id in invoice_ids:
            row = ar.get(invoice_id)
            if row is None:
                raise ValueError(f"Hóa đơn {invoice_id} không thuộc hồ sơ")
            remaining = parse_int(row["con_lai_vnd"])
            if remaining <= 0:
                raise ValueError(f"Hóa đơn {invoice_id} không còn dư thu")
            collected = int(remaining * (1 - discount_pct))
            src_idx = _week_index_for_date(weekly, str(row["ngay_thu_du_kien"]))
            if src_idx is None or original_inflows[src_idx] < remaining:
                raise ValueError(f"Không đối chiếu được hóa đơn {invoice_id} với dòng thu gốc")
            original_inflows[src_idx] -= remaining
            weekly[src_idx]["thu_ky_vong_vnd"] = str(
                parse_int(weekly[src_idx]["thu_ky_vong_vnd"]) - remaining
            )
            weekly[0]["thu_ky_vong_vnd"] = str(parse_int(weekly[0]["thu_ky_vong_vnd"]) + collected)
            applied.append(
                f"Thu sớm {invoice_id}: {collected:,} VND về tuần 1 (chiết khấu {discount_pct:.0%})"
            )
        return applied

    @staticmethod
    def _apply_ap_extension(
        weekly: list[dict[str, Any]],
        ap: dict[str, dict[str, Any]],
        bill_ids: list[str],
        extra_days: int,
        original_outflows: list[int],
        payables_after_horizon: list[DeferredPayable],
    ) -> list[str]:
        """Shift outflows once and report obligations due after week 26 separately."""
        if not bill_ids:
            raise ValueError("Đòn bẩy dãn nợ NCC cần ít nhất một bill_id")
        applied: list[str] = []
        for bill_id in bill_ids:
            row = ap.get(bill_id)
            if row is None:
                raise ValueError(f"Khoản phải trả {bill_id} không thuộc hồ sơ")
            remaining = parse_int(row["con_lai_vnd"])
            if remaining <= 0:
                raise ValueError(f"Khoản phải trả {bill_id} không còn dư nợ")
            if row["trang_thai"] == "qua_han":
                raise ValueError(
                    f"Khoản phải trả {bill_id} đã quá hạn, cần xử lý trước khi giãn nợ"
                )
            due = str(row["han_thanh_toan"])
            src_idx = _week_index_for_date(weekly, due)
            if src_idx is None or original_outflows[src_idx] < remaining:
                raise ValueError(f"Không đối chiếu được khoản phải trả {bill_id} với dòng chi gốc")
            original_outflows[src_idx] -= remaining
            weekly[src_idx]["chi_ky_vong_vnd"] = str(
                parse_int(weekly[src_idx]["chi_ky_vong_vnd"]) - remaining
            )
            new_due = (date.fromisoformat(due) + timedelta(days=extra_days)).isoformat()
            dst_idx = _week_index_for_date(weekly, new_due)
            if dst_idx is not None:
                weekly[dst_idx]["chi_ky_vong_vnd"] = str(
                    parse_int(weekly[dst_idx]["chi_ky_vong_vnd"]) + remaining
                )
            elif new_due > str(weekly[-1]["ngay_ket_thuc"]):
                payables_after_horizon.append(
                    DeferredPayable(bill_id=bill_id, amount_vnd=remaining, revised_due_date=new_due)
                )
            else:
                raise ValueError(f"Không đối chiếu được ngày thanh toán mới của {bill_id}")
            applied.append(f"Dãn nợ {bill_id}: {remaining:,} VND dời sang {new_due}")
        return applied
