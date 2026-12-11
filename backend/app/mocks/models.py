"""Pydantic response schemas for mock external services with provenance metadata."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE, ILLUSTRATIVE_USD_VND_RATE, NON_APPROVAL_DISCLAIMER


class Provenance(BaseModel):
    """Data lineage metadata tracing output fields back to dataset tables/records."""

    source_system: str
    source_tables: list[str]
    record_ids: list[str]
    query_sme_id: str


class CICReportResponse(BaseModel):
    """Simulated CIC credit bureau inquiry response."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    consent_id: str
    sme_id: str
    ma_so_thue_masked: str
    loai_hinh: str
    nhom_no_cic: int
    no_qua_han: bool
    ngan_hang_chinh: str
    du_no_hien_huu_vnd: int
    han_muc_tong_vnd: int
    han_muc_chua_dung_vnd: int
    lai_suat_han_muc_hien_huu: float
    loai_tsbd: str
    gia_tri_tsbd_vnd: int
    cic_authorization_doc_status: str
    risk_flags: list[str] = Field(default_factory=list)
    provenance: Provenance


class VNDAccountSummary(BaseModel):
    """VND payment account summary from Core Banking."""

    account_id: str
    ngan_hang: str
    so_tai_khoan_masked: str
    loai_tai_khoan: str
    loai_tien: str = "VND"
    ngay_dau_ky: str
    so_du_dau_ky_vnd: int
    so_du_so_sach_vnd: int
    so_du_kha_dung_vnd: int
    giao_dich_cho_xu_ly_vnd: int
    ngay_sao_ke: str


class USDAccountSummary(BaseModel):
    """USD account summary kept strictly separated from VND cashflow forecasts."""

    account_id: str
    ngan_hang: str
    so_tai_khoan_masked: str
    loai_tai_khoan: str
    loai_tien: str = "USD"
    balance_usd: int
    available_usd: int
    illustrative_fx_rate: int = ILLUSTRATIVE_USD_VND_RATE
    excluded_from_vnd_forecast: bool = True
    ngay_sao_ke: str
    note: str = "Số dư USD không được tự động cộng vào dự báo VND."


class CashflowReconciliation(BaseModel):
    """Statement-to-closing-balance reconciliation per VND account (docs/queries.sql)."""

    account_id: str
    so_du_dau_ky_vnd: int
    total_credit_vnd: int
    total_debit_vnd: int
    expected_closing_vnd: int
    so_du_so_sach_vnd: int
    difference_vnd: int
    is_reconciled: bool


class RecentTransactionItem(BaseModel):
    """Redacted transaction entry from bank_transactions."""

    txn_id: str
    account_id: str
    ngay: str
    huong: str
    so_tien_vnd: int
    loai: str
    doi_tac: str
    noi_dung: str
    kenh: str


class TransactionSummary(BaseModel):
    """Aggregate 12-month transaction summary separating rut_von_chu entries."""

    total_transactions: int
    operating_inflow_vnd: int
    operating_outflow_vnd: int
    rut_von_chu_vnd: int
    chi_lai_vay_vnd: int
    recent_transactions: list[RecentTransactionItem] = Field(default_factory=list)


class ExistingCreditLimitSummary(BaseModel):
    """Existing working-capital credit facility summary from Core Banking."""

    ngan_hang_chinh: str
    du_no_hien_huu_vnd: int
    han_muc_tong_vnd: int
    han_muc_chua_dung_vnd: int
    lai_suat_han_muc_hien_huu: float


class CoreBankingResponse(BaseModel):
    """Simulated Core Banking accounts, balances, reconciliation, and transactions."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    consent_id: str
    sme_id: str
    total_available_vnd: int
    vnd_accounts: list[VNDAccountSummary] = Field(default_factory=list)
    usd_accounts: list[USDAccountSummary] = Field(default_factory=list)
    reconciliation: list[CashflowReconciliation] = Field(default_factory=list)
    all_vnd_reconciled: bool
    transaction_summary: TransactionSummary
    existing_credit_limit: ExistingCreditLimitSummary
    provenance: Provenance


class EInvoiceReceivableItem(BaseModel):
    """Open accounts receivable invoice detail supporting repayment-source traceability."""

    invoice_id: str
    customer_id: str
    phan_loai_khach: str
    ngay_hoa_don: str
    han_thanh_toan: str
    ngay_thu_du_kien: str
    gia_tri_vnd: int
    con_lai_vnd: int
    trang_thai: str
    xac_nhan_cong_no: bool
    bo_chung_tu_xuat: bool
    ngoai_te: str


class EInvoicePayableItem(BaseModel):
    """Open accounts payable bill detail ordered by due date."""

    bill_id: str
    supplier_id: str
    ngay_hoa_don: str
    han_thanh_toan: str
    gia_tri_vnd: int
    con_lai_vnd: int
    trang_thai: str


class EInvoiceResponse(BaseModel):
    """Simulated e-Invoice & Tax/AR/AP synchronization response."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    consent_id: str
    sme_id: str
    co_hoa_don_dien_tu: bool
    tax_declaration_doc_status: str
    open_ar_count: int
    total_open_ar_vnd: int
    overdue_ar_count: int
    overdue_ar_vnd: int
    confirmed_b2b_ar_vnd: int
    marketplace_pending_ar_vnd: int
    export_doc_ar_vnd: int
    open_ap_count: int
    total_open_ap_vnd: int
    overdue_ap_count: int
    overdue_ap_vnd: int
    case_cong_no_xac_nhan_vnd: int
    case_doanh_thu_san_cho_ve_vnd: int
    case_chung_tu_xuat_vnd: int
    ngay_chi_trong_yeu: str
    top_open_receivables: list[EInvoiceReceivableItem] = Field(default_factory=list)
    upcoming_payables: list[EInvoicePayableItem] = Field(default_factory=list)
    provenance: Provenance
