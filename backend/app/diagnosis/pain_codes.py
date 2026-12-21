"""BR-03 / Section 8.6: deterministic P01-P16 cause-label assignment.

Sixteen standardized pain codes are assigned by deterministic rules over the
dataset tables; the full rule register lives in docs/pain-code-rules.md.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE
from app.db import get_readonly_connection, parse_int
from app.formatting import fmt_dec, fmt_int, fmt_pct
from app.rules.appendix_a import (
    AppendixARuleEngine,
    evaluate_product_eligibility,
    is_product_in_advisory_scope,
)

PAIN_CATALOGUE: dict[str, str] = {
    "P01": "Khách hàng trả chậm hơn điều khoản",
    "P02": "Đơn hàng lớn phải ứng nguyên liệu trước khi thu tiền",
    "P03": "Chuỗi bán lẻ hoặc siêu thị chiếm dụng vốn",
    "P04": "Sàn thương mại điện tử giữ doanh thu nhiều ngày",
    "P05": "Không có dự báo dòng tiền 13 tuần",
    "P06": "Hạn mức ngân hàng đã dùng gần hết",
    "P07": "Không đủ tài sản bảo đảm cho khoản vay mới",
    "P08": "Hồ sơ đề nghị cấp tín dụng chưa đầy đủ",
    "P09": "Mùa vụ buộc phải gom nguyên liệu trong một lần",
    "P10": "Chủ doanh nghiệp đang lấy tiền cá nhân đắp tạm",
    "P11": "Phải trả lương đúng hạn dù chưa thu được nợ",
    "P12": "Nhà cung cấp đe dọa ngừng giao nếu trễ hạn",
    "P13": "Có hợp đồng có lãi nhưng không đủ tiền để nhận",
    "P14": "Khó so sánh chi phí thực giữa các kênh tài trợ",
    "P15": "Nợ cũ đã quá hạn, khó được duyệt thêm",
    "P16": "Doanh thu còn nhưng lợi nhuận vận hành âm",
}

PAYROLL_URGENT_DAY = 5
PAYROLL_URGENT_WINDOW_DAYS = 4
LIMIT_NEARLY_EXHAUSTED_RATIO = 0.10
SUPERMARKET_LONG_TERMS_DAYS = 60
EBITDA_CORROBORATION_MONTHS = 6

Severity = Literal["info", "warning", "critical"]


class PainCodeResult(BaseModel):
    """One P01-P16 catalogue entry with its deterministic match outcome."""

    code: str
    name: str
    matched: bool
    severity: Severity = "info"
    detail: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)


class PayrollUrgency(BaseModel):
    """Payroll obligation timing used for the P11 urgency flag (F9)."""

    payroll_date: str
    days_until: int
    amount_vnd: int
    urgent: bool


def _row(conn: Any, sql: str, params: tuple[Any, ...]) -> Any:
    return conn.execute(sql, params).fetchone()


def _safe_row(conn: Any, sql: str, params: tuple[Any, ...], default: Any) -> Any:
    """Run a COUNT/SUM query, returning default when the table is absent."""
    try:
        row = conn.execute(sql, params).fetchone()
    except sqlite3.OperationalError:
        return default
    return row if row is not None else default


def _safe_rows(conn: Any, sql: str, params: tuple[Any, ...]) -> list[Any]:
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def assign_pain_codes(
    db_path: Path,
    sme_id: str,
    *,
    funding_need_26w_vnd: int = 0,
) -> tuple[list[PainCodeResult], PayrollUrgency | None, int]:
    """Assign P01-P16 deterministically; also return payroll urgency + anchors."""
    normalized = sme_id.strip()
    as_of = date.fromisoformat(AS_OF_DATE)
    rules = AppendixARuleEngine(Path(db_path))
    case = rules.load_case(normalized)

    with get_readonly_connection(Path(db_path)) as conn:
        case_row = _row(
            conn,
            "SELECT han_muc_tong_vnd, han_muc_chua_dung_vnd, loai_tsbd, gia_tri_tsbd_vnd, "
            "no_qua_han, nhom_no_cic, doanh_thu_san_cho_ve_vnd, ngay_thu_vu_du_kien, "
            "loi_nhuan_gop_pct, chi_phi_van_hanh_tren_doanh_thu, so_ngay_co_the_tu_xoay "
            "FROM working_capital_cases WHERE sme_id = ?",
            (normalized,),
        )
        ar_rows = _safe_rows(
            conn,
            "SELECT invoice_id, con_lai_vnd, trang_thai, ngay_thu_du_kien, phan_loai_khach "
            "FROM accounts_receivable WHERE sme_id = ?",
            (normalized,),
        )
        ap_overdue = _safe_row(
            conn,
            "SELECT COUNT(*), COALESCE(SUM(CAST(con_lai_vnd AS INTEGER)), 0) "
            "FROM accounts_payable WHERE sme_id = ? AND trang_thai = 'qua_han' "
            "AND CAST(con_lai_vnd AS INTEGER) > 0",
            (normalized,),
            (0, 0),
        )
        order_rows = _safe_rows(
            conn,
            "SELECT order_id, gia_tri_hop_dong_vnd, chi_phi_thuc_hien_vnd, trang_thai "
            "FROM sales_orders WHERE sme_id = ?",
            (normalized,),
        )
        supermarket = _safe_row(
            conn,
            "SELECT COUNT(*) FROM customers WHERE sme_id = ? AND phan_loai = 'sieu_thi' "
            "AND CAST(dieu_khoan_ngay AS INTEGER) >= ?",
            (normalized, SUPERMARKET_LONG_TERMS_DAYS),
            (0,),
        )[0]
        anchors = _safe_row(
            conn,
            "SELECT COUNT(*) FROM customers WHERE sme_id = ? AND la_anchor = '1'",
            (normalized,),
            (0,),
        )[0]
        payroll = _safe_row(
            conn,
            "SELECT ngay_trong_thang, ngay_thanh_toan_toi, so_tien_moi_ky_vnd "
            "FROM recurring_expenses WHERE sme_id = ? AND loai = 'luong' "
            "ORDER BY ngay_thanh_toan_toi LIMIT 1",
            (normalized,),
            None,
        )
        missing_docs = _safe_row(
            conn,
            "SELECT COUNT(*) FROM credit_file_items WHERE sme_id = ? AND trang_thai = 'thieu'",
            (normalized,),
            (0,),
        )[0]
        forecast_weeks = _safe_row(
            conn,
            "SELECT COUNT(*) FROM weekly_cashflow_forecast WHERE sme_id = ?",
            (normalized,),
            (0,),
        )[0]
        rut_von = _safe_row(
            conn,
            "SELECT COUNT(*), COALESCE(SUM(CAST(so_tien_vnd AS INTEGER)), 0) "
            "FROM bank_transactions WHERE sme_id = ? AND loai = 'rut_von_chu'",
            (normalized,),
            (0, 0),
        )
        ebitda_negative = _safe_row(
            conn,
            "SELECT COUNT(*) FROM monthly_financials WHERE sme_id = ? "
            "AND CAST(ebitda_vnd AS INTEGER) < 0",
            (normalized,),
            (0,),
        )[0]

    out: dict[str, PainCodeResult] = {}

    def put(
        code: str,
        matched: bool,
        severity: Severity = "info",
        detail: str = "",
        evidence: dict[str, Any] | None = None,
    ) -> None:
        out[code] = PainCodeResult(
            code=code,
            name=PAIN_CATALOGUE[code],
            matched=matched,
            severity=severity,
            detail=detail,
            evidence=evidence or {},
        )

    open_ar = [r for r in ar_rows if parse_int(r["con_lai_vnd"]) > 0]
    overdue = [r for r in open_ar if str(r["trang_thai"]) == "qua_han"]
    past_expected = [
        r
        for r in open_ar
        if str(r["ngay_thu_du_kien"] or "").strip()
        and date.fromisoformat(str(r["ngay_thu_du_kien"])) < as_of
    ]
    late_total = sum(parse_int(r["con_lai_vnd"]) for r in overdue) + sum(
        parse_int(r["con_lai_vnd"]) for r in past_expected if r not in overdue
    )
    put(
        "P01",
        bool(overdue or past_expected),
        "critical" if late_total >= funding_need_26w_vnd > 0 else "warning",
        f"{len(overdue)} hóa đơn quá hạn, {len(past_expected)} khoản thu dự kiến đã trễ, "
        f"tổng {fmt_int(late_total)} VND.",
        {"invoice_ids": [str(r["invoice_id"]) for r in (overdue + past_expected)][:10]},
    )

    advance_orders = [
        r
        for r in order_rows
        if str(r["trang_thai"]) == "da_ky_chua_giao" and parse_int(r["chi_phi_thuc_hien_vnd"]) > 0
    ]
    put(
        "P02",
        bool(advance_orders),
        "warning",
        f"{len(advance_orders)} đơn đã ký chưa giao cần ứng chi phí thực hiện trước khi thu.",
        {"order_ids": [str(r["order_id"]) for r in advance_orders][:10]},
    )

    supermarket_open = [r for r in open_ar if str(r["phan_loai_khach"]) == "sieu_thi"]
    put(
        "P03",
        bool(supermarket and supermarket_open),
        "warning",
        f"{len(supermarket_open)} khoản phải thu từ chuỗi siêu thị (kỳ hạn "
        f"≥ {SUPERMARKET_LONG_TERMS_DAYS} ngày) đang chiếm dụng vốn.",
    )

    marketplace = parse_int(case_row["doanh_thu_san_cho_ve_vnd"]) if case_row else 0
    put(
        "P04",
        marketplace > 0,
        "warning",
        f"Doanh thu sàn TMĐT đang chờ về {fmt_int(marketplace)} VND.",
        {"doanh_thu_san_cho_ve_vnd": marketplace},
    )

    put(
        "P05",
        int(forecast_weeks) < 13,
        "critical",
        f"Hồ sơ chỉ có {forecast_weeks} tuần dự báo; cần đủ 13 tuần đầu để đánh giá.",
    )

    limit_total = parse_int(case_row["han_muc_tong_vnd"]) if case_row else 0
    limit_left = parse_int(case_row["han_muc_chua_dung_vnd"]) if case_row else 0
    near_exhausted = limit_total > 0 and limit_left / limit_total < LIMIT_NEARLY_EXHAUSTED_RATIO
    put(
        "P06",
        near_exhausted,
        "warning",
        f"Hạn mức còn trống {fmt_int(limit_left)}/{fmt_int(limit_total)} VND "
        f"(< {fmt_pct(LIMIT_NEARLY_EXHAUSTED_RATIO, 0)}).",
    )

    no_collateral = str(case_row["loai_tsbd"] or "khong") == "khong" if case_row else True
    put(
        "P07",
        no_collateral,
        "info",
        "Không có tài sản bảo đảm cứng; các kênh yêu cầu TSBD bị loại.",
    )

    put(
        "P08",
        int(missing_docs) > 0,
        "warning",
        f"Hồ sơ tín dụng còn thiếu {missing_docs} giấy tờ chung.",
    )

    harvest = str(case_row["ngay_thu_vu_du_kien"] or "").strip() if case_row else ""
    put(
        "P09",
        bool(harvest),
        "info",
        f"Có ngày thu vụ dự kiến {harvest}: nhu cầu gom nguyên liệu theo mùa vụ.",
        {"ngay_thu_vu_du_kien": harvest},
    )

    put(
        "P10",
        int(rut_von[0]) > 0,
        "info",
        f"{rut_von[0]} bút toán rút vốn chủ ({fmt_int(int(rut_von[1]))} VND) là khoản bù trừ "
        "kỹ thuật (balancing), không tính vào chi phí vận hành hay nguyên nhân thiếu tiền.",
    )

    payroll_urgency: PayrollUrgency | None = None
    if payroll and parse_int(payroll["ngay_trong_thang"]) <= PAYROLL_URGENT_DAY:
        payroll_date = str(payroll["ngay_thanh_toan_toi"])
        days_until = (date.fromisoformat(payroll_date) - as_of).days
        self_rotate = parse_int(case_row["so_ngay_co_the_tu_xoay"]) if case_row else 0
        urgent = 0 <= days_until <= PAYROLL_URGENT_WINDOW_DAYS and self_rotate == 0
        payroll_urgency = PayrollUrgency(
            payroll_date=payroll_date,
            days_until=days_until,
            amount_vnd=parse_int(payroll["so_tien_moi_ky_vnd"]),
            urgent=urgent,
        )
        put(
            "P11",
            True,
            "critical" if urgent else "warning",
            f"Phải trả lương ngày {payroll_date} (còn {days_until} ngày), "
            f"{fmt_int(parse_int(payroll['so_tien_moi_ky_vnd']))} VND, trong khi chưa thu được nợ.",
            {"payroll_date": payroll_date, "days_until": days_until, "urgent": urgent},
        )
    else:
        put("P11", False)

    put(
        "P12",
        int(ap_overdue[0]) > 0,
        "warning",
        f"{ap_overdue[0]} khoản phải trả NCC quá hạn, tổng {fmt_int(int(ap_overdue[1]))} VND; "
        "rủi ro ngừng giao hàng, không đề xuất dãn thêm các khoản này.",
    )

    profitable_orders = [
        r
        for r in order_rows
        if str(r["trang_thai"]) == "da_ky_chua_giao"
        and parse_int(r["gia_tri_hop_dong_vnd"]) > parse_int(r["chi_phi_thuc_hien_vnd"])
    ]
    put(
        "P13",
        bool(profitable_orders) and funding_need_26w_vnd > 0,
        "warning",
        f"{len(profitable_orders)} hợp đồng có lãi nhưng thiếu tiền thực hiện.",
        {"order_ids": [str(r["order_id"]) for r in profitable_orders][:10]},
    )

    products = [p for p in rules.load_products() if is_product_in_advisory_scope(case, p)]
    eligible_count = sum(1 for p in products if evaluate_product_eligibility(case, p).eligible)
    put(
        "P14",
        eligible_count >= 2,
        "info",
        f"{eligible_count} sản phẩm đủ điều kiện Appendix A; cần so sánh chi phí thực, "
        "tốc độ giải ngân và kỳ hạn trước khi chọn.",
        {"eligible_products": eligible_count},
    )

    overdue_debt = (
        str(case_row["no_qua_han"]) == "1" or parse_int(case_row["nhom_no_cic"]) >= 3
        if case_row
        else False
    )
    put(
        "P15",
        bool(overdue_debt),
        "critical",
        "Hồ sơ có nợ quá hạn hoặc nhóm nợ CIC từ 3 trở lên; kênh cấp mới bị chặn.",
    )

    gross_delta = (
        Decimal(str(case_row["loi_nhuan_gop_pct"] or "0"))
        - Decimal(str(case_row["chi_phi_van_hanh_tren_doanh_thu"] or "0"))
        if case_row
        else Decimal(0)
    )
    structural = gross_delta < Decimal("-0.005") or int(ebitda_negative) >= (
        EBITDA_CORROBORATION_MONTHS
    )
    put(
        "P16",
        structural,
        "critical" if gross_delta < Decimal("-0.005") else "warning",
        f"Biên gộp trừ chi phí vận hành/doanh thu = {fmt_dec(float(gross_delta * 100), 2)}%; "
        f"EBITDA âm {ebitda_negative}/12 tháng.",
        {"ebitda_negative_months": int(ebitda_negative)},
    )

    ordered = [out[code] for code in PAIN_CATALOGUE]
    return ordered, payroll_urgency, int(anchors)
