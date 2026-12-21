"""Non-credit optimization: simulate early collection, AP extension, owner capital (BR-04)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CashflowForecast, DeferredPayable, OptimizeRequest, WeeklyBalance
from app.db import get_readonly_connection, parse_int
from app.diagnosis.models import OptimizeResponse
from app.formatting import fmt_int, fmt_pct
from app.mocks.models import Provenance


def _week_index_for_date(weeks: list[WeeklyBalance], day: str) -> int | None:
    """Return the index of the forecast week containing `day` (YYYY-MM-DD)."""
    for idx, week in enumerate(weeks):
        if week.start <= day <= week.end:
            return idx
    return None


def select_mappable_payments(
    weeks: list[WeeklyBalance], records: list[dict[str, Any]], *, receivable: bool
) -> list[dict[str, Any]]:
    """Suggest only cash movements that can be removed from the baseline once."""
    remaining = [week.inflow_vnd if receivable else week.outflow_vnd for week in weeks]
    date_key = "ngay_thu_du_kien" if receivable else "han_thanh_toan"
    selected = []
    for row in sorted(records, key=lambda item: -parse_int(item["con_lai_vnd"])):
        amount = parse_int(row["con_lai_vnd"])
        if amount <= 0 or (not receivable and row["trang_thai"] != "chua_den_han"):
            continue
        index = _week_index_for_date(weeks, str(row[date_key]))
        if index is None or (receivable and index == 0) or remaining[index] < amount:
            continue
        remaining[index] -= amount
        selected.append(row)
        if len(selected) == 5:
            break
    return selected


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

        opening, applied, payables_after_horizon = self.apply_changes(
            request, baseline, weekly, ar.values(), ap.values()
        )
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
            non_credit=request,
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
    def apply_changes(
        request: OptimizeRequest,
        baseline: CashflowForecast,
        weekly: list[dict[str, Any]],
        receivables: Iterable[dict[str, Any]],
        payables: Iterable[dict[str, Any]],
    ) -> tuple[int, list[str], list[DeferredPayable]]:
        """Apply one validated plan to the forecast and records used for repayment."""
        ar = {str(row["invoice_id"]): row for row in receivables}
        ap = {str(row["bill_id"]): row for row in payables}
        opening = baseline.opening_balance_vnd
        applied: list[str] = []
        payables_after_horizon: list[DeferredPayable] = []
        original_inflows = [parse_int(row["thu_ky_vong_vnd"]) for row in weekly]
        original_outflows = [parse_int(row["chi_ky_vong_vnd"]) for row in weekly]
        used_invoices: set[str] = set()
        used_bills: set[str] = set()

        for lever in request.levers:
            if lever.lever == "thu_som_cong_no":
                ids = NonCreditOptimizer._claim_ids(lever.invoice_ids, used_invoices, "hóa đơn")
                applied += NonCreditOptimizer._apply_early_collection(
                    weekly, baseline.weeks, ar, ids, lever.discount_pct, original_inflows
                )
            elif lever.lever == "dan_no_ncc":
                ids = NonCreditOptimizer._claim_ids(lever.bill_ids, used_bills, "khoản phải trả")
                applied += NonCreditOptimizer._apply_ap_extension(
                    weekly,
                    baseline.weeks,
                    ap,
                    ids,
                    lever.extra_days,
                    original_outflows,
                    payables_after_horizon,
                )
            elif lever.lever == "von_chu":
                if lever.amount_vnd <= 0:
                    raise ValueError("Đòn bẩy vốn chủ cần amount_vnd > 0")
                opening += lever.amount_vnd
                applied.append(f"Bổ sung vốn chủ {fmt_int(lever.amount_vnd)} VND vào số dư đầu kỳ")
        return opening, applied, payables_after_horizon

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
        weeks: list[WeeklyBalance],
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
            src_idx = _week_index_for_date(weeks, str(row["ngay_thu_du_kien"]))
            if src_idx is None or original_inflows[src_idx] < remaining:
                raise ValueError(f"Không đối chiếu được hóa đơn {invoice_id} với dòng thu gốc")
            original_inflows[src_idx] -= remaining
            weekly[src_idx]["thu_ky_vong_vnd"] = str(
                parse_int(weekly[src_idx]["thu_ky_vong_vnd"]) - remaining
            )
            weekly[0]["thu_ky_vong_vnd"] = str(parse_int(weekly[0]["thu_ky_vong_vnd"]) + collected)
            row["ngay_thu_du_kien"] = weeks[0].start
            row["con_lai_vnd"] = collected
            applied.append(
                f"Thu sớm {invoice_id}: {fmt_int(collected)} VND về tuần 1 "
                f"(chiết khấu {fmt_pct(discount_pct, 0)})"
            )
        return applied

    @staticmethod
    def _apply_ap_extension(
        weekly: list[dict[str, Any]],
        weeks: list[WeeklyBalance],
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
            src_idx = _week_index_for_date(weeks, due)
            if src_idx is None or original_outflows[src_idx] < remaining:
                raise ValueError(f"Không đối chiếu được khoản phải trả {bill_id} với dòng chi gốc")
            original_outflows[src_idx] -= remaining
            weekly[src_idx]["chi_ky_vong_vnd"] = str(
                parse_int(weekly[src_idx]["chi_ky_vong_vnd"]) - remaining
            )
            new_due = (date.fromisoformat(due) + timedelta(days=extra_days)).isoformat()
            dst_idx = _week_index_for_date(weeks, new_due)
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
            applied.append(f"Dãn nợ {bill_id}: {fmt_int(remaining)} VND dời sang {new_due}")
        return applied
