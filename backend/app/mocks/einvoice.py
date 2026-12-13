"""Simulated e-Invoice & Tax/AR/AP synchronization service."""

from __future__ import annotations

from pathlib import Path

from app.db import get_readonly_connection, parse_bool_flag, parse_int
from app.mocks.models import (
    EInvoicePayableItem,
    EInvoiceReceivableItem,
    EInvoiceResponse,
    Provenance,
)
from app.security.consent import ConsentRequiredError, ConsentStore, SMENotFoundError


class MockEInvoiceService:
    """Provides simulated e-invoice eligibility flag, open AR/AP breakdown, and due dates."""

    def __init__(self, db_path: Path, consent_store: ConsentStore) -> None:
        self._db_path = Path(db_path)
        self._consent_store = consent_store

    def get_summary(self, sme_id: str, top_n: int = 10) -> EInvoiceResponse:
        """Fetch e-invoice & AR/AP snapshot for sme_id after verifying 'e_invoice' consent."""
        normalized_sme = sme_id.strip()
        consent = self._consent_store.get_active_consent(normalized_sme, "e_invoice")
        if consent is None:
            raise ConsentRequiredError(normalized_sme, "e_invoice")

        with get_readonly_connection(self._db_path) as conn:
            case_row = conn.execute(
                """
                SELECT
                    case_id,
                    co_hoa_don_dien_tu,
                    cong_no_xac_nhan_vnd,
                    doanh_thu_san_cho_ve_vnd,
                    chung_tu_xuat_vnd,
                    ngay_chi_trong_yeu
                FROM working_capital_cases
                WHERE sme_id = ?
                """,
                (normalized_sme,),
            ).fetchone()

            if case_row is None:
                raise SMENotFoundError(normalized_sme)

            tax_doc_row = conn.execute(
                """
                SELECT trang_thai
                FROM credit_file_items
                WHERE sme_id = ? AND ma_ho_so = 'to_khai_thue'
                LIMIT 1
                """,
                (normalized_sme,),
            ).fetchone()

            ar_rows = conn.execute(
                """
                SELECT
                    invoice_id,
                    customer_id,
                    phan_loai_khach,
                    ngay_hoa_don,
                    han_thanh_toan,
                    ngay_thu_du_kien,
                    gia_tri_vnd,
                    con_lai_vnd,
                    trang_thai,
                    xac_nhan_cong_no,
                    bo_chung_tu_xuat,
                    ngoai_te
                FROM accounts_receivable
                WHERE sme_id = ?
                """,
                (normalized_sme,),
            ).fetchall()

            ap_rows = conn.execute(
                """
                SELECT
                    bill_id,
                    supplier_id,
                    ngay_hoa_don,
                    han_thanh_toan,
                    gia_tri_vnd,
                    con_lai_vnd,
                    trang_thai
                FROM accounts_payable
                WHERE sme_id = ?
                """,
                (normalized_sme,),
            ).fetchall()

        open_ar_items: list[EInvoiceReceivableItem] = []
        total_open_ar_vnd = 0
        overdue_ar_count = 0
        overdue_ar_vnd = 0
        confirmed_b2b_ar_vnd = 0
        marketplace_pending_ar_vnd = 0
        export_doc_ar_vnd = 0

        for row in ar_rows:
            con_lai = parse_int(row["con_lai_vnd"])
            status = str(row["trang_thai"] or "").strip()
            if con_lai <= 0 or status == "da_thu":
                continue

            customer_type = str(row["phan_loai_khach"] or "").strip()
            confirmed = parse_bool_flag(row["xac_nhan_cong_no"])
            export_doc = parse_bool_flag(row["bo_chung_tu_xuat"])

            total_open_ar_vnd += con_lai
            if status == "qua_han":
                overdue_ar_count += 1
                overdue_ar_vnd += con_lai
            if confirmed and customer_type != "san_tmdt":
                confirmed_b2b_ar_vnd += con_lai
            if customer_type == "san_tmdt":
                marketplace_pending_ar_vnd += con_lai
            if export_doc:
                export_doc_ar_vnd += con_lai

            open_ar_items.append(
                EInvoiceReceivableItem(
                    invoice_id=str(row["invoice_id"]),
                    customer_id=str(row["customer_id"] or ""),
                    phan_loai_khach=customer_type,
                    ngay_hoa_don=str(row["ngay_hoa_don"] or ""),
                    han_thanh_toan=str(row["han_thanh_toan"] or ""),
                    ngay_thu_du_kien=str(row["ngay_thu_du_kien"] or ""),
                    gia_tri_vnd=parse_int(row["gia_tri_vnd"]),
                    con_lai_vnd=con_lai,
                    trang_thai=status,
                    xac_nhan_cong_no=confirmed,
                    bo_chung_tu_xuat=export_doc,
                    ngoai_te=str(row["ngoai_te"] or "VND"),
                )
            )

        open_ar_items.sort(key=lambda item: (-item.con_lai_vnd, item.ngay_thu_du_kien))
        top_open_receivables = open_ar_items[: max(0, top_n)]

        open_ap_items: list[EInvoicePayableItem] = []
        total_open_ap_vnd = 0
        overdue_ap_count = 0
        overdue_ap_vnd = 0

        for row in ap_rows:
            con_lai = parse_int(row["con_lai_vnd"])
            status = str(row["trang_thai"] or "").strip()
            if con_lai <= 0 or status == "da_tra":
                continue

            total_open_ap_vnd += con_lai
            if status == "qua_han":
                overdue_ap_count += 1
                overdue_ap_vnd += con_lai

            open_ap_items.append(
                EInvoicePayableItem(
                    bill_id=str(row["bill_id"]),
                    supplier_id=str(row["supplier_id"] or ""),
                    ngay_hoa_don=str(row["ngay_hoa_don"] or ""),
                    han_thanh_toan=str(row["han_thanh_toan"] or ""),
                    gia_tri_vnd=parse_int(row["gia_tri_vnd"]),
                    con_lai_vnd=con_lai,
                    trang_thai=status,
                )
            )

        open_ap_items.sort(key=lambda item: (item.han_thanh_toan, -item.con_lai_vnd))
        upcoming_payables = open_ap_items[: max(0, top_n)]

        tax_status = str(tax_doc_row["trang_thai"]) if tax_doc_row is not None else "unknown"
        provenance_ids = [
            str(case_row["case_id"]),
            *[item.invoice_id for item in top_open_receivables],
            *[item.bill_id for item in upcoming_payables],
        ]

        return EInvoiceResponse(
            consent_id=consent.consent_id,
            sme_id=normalized_sme,
            co_hoa_don_dien_tu=parse_bool_flag(case_row["co_hoa_don_dien_tu"]),
            tax_declaration_doc_status=tax_status,
            open_ar_count=len(open_ar_items),
            total_open_ar_vnd=total_open_ar_vnd,
            overdue_ar_count=overdue_ar_count,
            overdue_ar_vnd=overdue_ar_vnd,
            confirmed_b2b_ar_vnd=confirmed_b2b_ar_vnd,
            marketplace_pending_ar_vnd=marketplace_pending_ar_vnd,
            export_doc_ar_vnd=export_doc_ar_vnd,
            open_ap_count=len(open_ap_items),
            total_open_ap_vnd=total_open_ap_vnd,
            overdue_ap_count=overdue_ap_count,
            overdue_ap_vnd=overdue_ap_vnd,
            case_cong_no_xac_nhan_vnd=parse_int(case_row["cong_no_xac_nhan_vnd"]),
            case_doanh_thu_san_cho_ve_vnd=parse_int(case_row["doanh_thu_san_cho_ve_vnd"]),
            case_chung_tu_xuat_vnd=parse_int(case_row["chung_tu_xuat_vnd"]),
            ngay_chi_trong_yeu=str(case_row["ngay_chi_trong_yeu"] or ""),
            top_open_receivables=top_open_receivables,
            upcoming_payables=upcoming_payables,
            provenance=Provenance(
                source_system="mock_e_invoice",
                source_tables=[
                    "working_capital_cases",
                    "accounts_receivable",
                    "accounts_payable",
                    "credit_file_items",
                ],
                record_ids=provenance_ids,
                query_sme_id=normalized_sme,
            ),
        )
