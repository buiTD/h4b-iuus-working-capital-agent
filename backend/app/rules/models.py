"""Typed domain and output models for the Appendix A product eligibility rule engine."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.db import parse_bool_flag, parse_float, parse_int
from app.mocks.models import Provenance

RuleId = Literal["A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8", "A9", "A10"]


class ProductNotFoundError(LookupError):
    """Raised when the requested product code does not exist in financing_products."""

    def __init__(self, ma_san_pham: str) -> None:
        self.ma_san_pham = ma_san_pham
        super().__init__(f"Không tìm thấy mã sản phẩm '{ma_san_pham}' trong danh mục tài trợ.")


class CaseProfile(BaseModel):
    """Typed SME case profile parsed safely from working_capital_cases."""

    case_id: str
    sme_id: str
    loai_hinh: str
    ma_nganh: str
    nganh: str = ""
    pham_vi_tu_van: str
    so_nam_hoat_dong: int
    so_thang_hoat_dong: int
    co_hoa_don_dien_tu: bool
    doanh_thu_12_thang_vnd: int
    nhom_no_cic: int
    no_qua_han: bool
    ngan_hang_chinh: str
    han_muc_chua_dung_vnd: int
    loai_tsbd: str
    gia_tri_tsbd_vnd: int
    cong_no_xac_nhan_vnd: int
    doanh_thu_san_cho_ve_vnd: int
    chi_phi_don_hang_vnd: int
    chung_tu_xuat_vnd: int
    co_chuong_trinh_chuoi: bool
    co_bo_chung_tu_xuat: bool

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> CaseProfile:
        """Construct a CaseProfile from a SQLite Row or dict."""
        return cls(
            case_id=str(row["case_id"] or "").strip(),
            sme_id=str(row["sme_id"] or "").strip(),
            loai_hinh=str(row["loai_hinh"] or "").strip(),
            ma_nganh=str(row["ma_nganh"] or "").strip(),
            nganh=str(row["nganh"] or "").strip(),
            pham_vi_tu_van=str(row["pham_vi_tu_van"] or "").strip(),
            so_nam_hoat_dong=parse_int(row["so_nam_hoat_dong"]),
            so_thang_hoat_dong=parse_int(row["so_thang_hoat_dong"]),
            co_hoa_don_dien_tu=parse_bool_flag(row["co_hoa_don_dien_tu"]),
            doanh_thu_12_thang_vnd=parse_int(row["doanh_thu_12_thang_vnd"]),
            nhom_no_cic=parse_int(row["nhom_no_cic"], default=1),
            no_qua_han=parse_bool_flag(row["no_qua_han"]),
            ngan_hang_chinh=str(row["ngan_hang_chinh"] or "").strip(),
            han_muc_chua_dung_vnd=parse_int(row["han_muc_chua_dung_vnd"]),
            loai_tsbd=str(row["loai_tsbd"] or "khong").strip() or "khong",
            gia_tri_tsbd_vnd=parse_int(row["gia_tri_tsbd_vnd"]),
            cong_no_xac_nhan_vnd=parse_int(row["cong_no_xac_nhan_vnd"]),
            doanh_thu_san_cho_ve_vnd=parse_int(row["doanh_thu_san_cho_ve_vnd"]),
            chi_phi_don_hang_vnd=parse_int(row["chi_phi_don_hang_vnd"]),
            chung_tu_xuat_vnd=parse_int(row["chung_tu_xuat_vnd"]),
            co_chuong_trinh_chuoi=parse_bool_flag(row["co_chuong_trinh_chuoi"]),
            co_bo_chung_tu_xuat=parse_bool_flag(row["co_bo_chung_tu_xuat"]),
        )


class FinancingProduct(BaseModel):
    """Typed financing product parsed safely from financing_products."""

    ma_san_pham: str
    nha_cung_cap: str
    nhom: str
    ten_san_pham: str
    han_muc_toi_da_vnd: int
    ty_le_ung_truoc: float
    nguon_tai_san: str
    cic_toi_da: int
    so_nam_hoat_dong_toi_thieu: int
    so_thang_hoat_dong_toi_thieu: int
    doanh_thu_toi_thieu_vnd: int
    yeu_cau_tsbd: str
    nganh_ap_dung: str
    yeu_cau_chuong_trinh_scf: bool
    pham_vi: str
    doi_tuong: str
    co_so_lai_suat: str = "minh_hoa"

    @property
    def allowed_industries(self) -> tuple[str, ...]:
        """Return allowed industry codes when nganh_ap_dung is restricted."""
        if self.nganh_ap_dung == "all" or not self.nganh_ap_dung:
            return ()
        return tuple(part.strip() for part in self.nganh_ap_dung.split("|") if part.strip())

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> FinancingProduct:
        """Construct a FinancingProduct from a SQLite Row or dict."""
        return cls(
            ma_san_pham=str(row["ma_san_pham"] or "").strip(),
            nha_cung_cap=str(row["nha_cung_cap"] or "").strip(),
            nhom=str(row["nhom"] or "").strip(),
            ten_san_pham=str(row["ten_san_pham"] or "").strip(),
            han_muc_toi_da_vnd=parse_int(row["han_muc_toi_da_vnd"]),
            ty_le_ung_truoc=parse_float(row["ty_le_ung_truoc"], default=1.0),
            nguon_tai_san=str(row["nguon_tai_san"] or "").strip(),
            cic_toi_da=parse_int(row["cic_toi_da"], default=1),
            so_nam_hoat_dong_toi_thieu=parse_int(row["so_nam_hoat_dong_toi_thieu"]),
            so_thang_hoat_dong_toi_thieu=parse_int(row["so_thang_hoat_dong_toi_thieu"]),
            doanh_thu_toi_thieu_vnd=parse_int(row["doanh_thu_toi_thieu_vnd"]),
            yeu_cau_tsbd=str(row["yeu_cau_tsbd"] or "khong").strip() or "khong",
            nganh_ap_dung=str(row["nganh_ap_dung"] or "all").strip() or "all",
            yeu_cau_chuong_trinh_scf=parse_bool_flag(row["yeu_cau_chuong_trinh_scf"]),
            pham_vi=str(row["pham_vi"] or "").strip(),
            doi_tuong=str(row["doi_tuong"] or "doanh_nghiep").strip(),
            co_so_lai_suat=str(row["co_so_lai_suat"] or "minh_hoa").strip(),
        )


class RuleViolation(BaseModel):
    """Single Appendix A rule failure with traceable evidence."""

    rule_id: RuleId
    code: str
    message: str
    evidence: dict[str, Any] = Field(default_factory=dict)


class ProductEligibilityResult(BaseModel):
    """Eligibility evaluation output for a single (sme_id, ma_san_pham) pair."""

    sme_id: str
    ma_san_pham: str
    nha_cung_cap: str
    nhom: str
    ten_san_pham: str
    pham_vi_san_pham: str
    eligible: bool
    first_rule_id: RuleId | None = None
    first_reason: str
    all_violations: list[RuleViolation] = Field(default_factory=list)
    funding_source_value_vnd: int | None = None
    effective_cap_vnd: int | None = None


class CaseEligibilitySummary(BaseModel):
    """Full eligibility screening summary for a single SME across product catalogue."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    consent_id: str | None = None
    sme_id: str
    pham_vi_tu_van: str
    loai_hinh: str
    in_scope_total: int
    eligible_count: int
    ineligible_count: int
    eligible_products: list[ProductEligibilityResult] = Field(default_factory=list)
    ineligible_products: list[ProductEligibilityResult] = Field(default_factory=list)
    out_of_scope_products: list[ProductEligibilityResult] = Field(default_factory=list)
    vpbank_eligible_products: list[str] = Field(default_factory=list)
    closest_vpbank_blocker: ProductEligibilityResult | None = None
    provenance: Provenance


class CreditFileChecklist(BaseModel):
    """Missing/available credit documents for one product option (BR-11)."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    ma_san_pham: str
    ten_san_pham: str
    missing_documents: list[str] = Field(default_factory=list)
    available_documents: list[str] = Field(default_factory=list)
    provenance: Provenance
