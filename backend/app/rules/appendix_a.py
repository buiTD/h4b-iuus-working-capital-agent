"""Deterministic implementation of the 10 binding product conditions (Appendix A)."""

from __future__ import annotations

from pathlib import Path

from app.db import get_readonly_connection
from app.mocks.models import Provenance
from app.rules.models import (
    CaseEligibilitySummary,
    CaseProfile,
    FinancingProduct,
    ProductEligibilityResult,
    ProductNotFoundError,
    RuleViolation,
)
from app.security.consent import SMENotFoundError

HARD_COLLATERAL_TYPES = frozenset({"bat_dong_san", "may_moc", "so_tiet_kiem"})
INVENTORY_OR_HARD_TYPES = HARD_COLLATERAL_TYPES | frozenset({"hang_ton"})
AGRICULTURAL_ASSET_TYPES = frozenset({"dat_nong_nghiep", "kho_nong_san"})

VPB_REV_UNSECURED_MIN_REVENUE_VND = 20_000_000_000
VPB_REV_UNSECURED_CAP_VND = 2_000_000_000
HOUSEHOLD_BUSINESS_TYPE = "Hộ kinh doanh"
ELIGIBLE_REASON = "Đạt điều kiện hồ sơ"


def is_product_in_advisory_scope(case: CaseProfile, product: FinancingProduct) -> bool:
    """Return True iff product belongs to the case's advisory scope (Section 5.1)."""
    if case.pham_vi_tu_van == "thi_truong":
        return product.pham_vi != "tu_van_vpbank"
    if case.pham_vi_tu_van == "chi_vpbank":
        return product.nha_cung_cap == "VPBank"
    return False


def _has_hard_collateral(case: CaseProfile) -> bool:
    return case.loai_tsbd in HARD_COLLATERAL_TYPES and case.gia_tri_tsbd_vnd > 0


def _has_inventory_or_hard(case: CaseProfile) -> bool:
    return case.loai_tsbd in INVENTORY_OR_HARD_TYPES and case.gia_tri_tsbd_vnd > 0


def _has_agricultural_asset(case: CaseProfile) -> bool:
    return case.loai_tsbd in AGRICULTURAL_ASSET_TYPES and case.gia_tri_tsbd_vnd > 0


def check_a1_scope_and_segment(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A1: Advisory scope (5.1) and enterprise vs household-business segmentation."""
    violations: list[RuleViolation] = []
    if case.pham_vi_tu_van == "thi_truong" and product.pham_vi == "tu_van_vpbank":
        violations.append(
            RuleViolation(
                rule_id="A1",
                code="OUT_OF_SCOPE_MARKET",
                message=(
                    "Sản phẩm chỉ áp dụng cho tư vấn VPBank, không nằm trong phạm vi thị trường"
                ),
                evidence={
                    "pham_vi_tu_van": case.pham_vi_tu_van,
                    "product_pham_vi": product.pham_vi,
                },
            )
        )
    elif case.pham_vi_tu_van == "chi_vpbank" and product.nha_cung_cap != "VPBank":
        violations.append(
            RuleViolation(
                rule_id="A1",
                code="OUT_OF_SCOPE_VPBANK",
                message="Hồ sơ thuộc phạm vi chỉ tư vấn VPBank",
                evidence={
                    "pham_vi_tu_van": case.pham_vi_tu_van,
                    "nha_cung_cap": product.nha_cung_cap,
                },
            )
        )

    is_hkd = case.loai_hinh == HOUSEHOLD_BUSINESS_TYPE
    if is_hkd and product.doi_tuong == "doanh_nghiep":
        violations.append(
            RuleViolation(
                rule_id="A1",
                code="SEGMENT_MISMATCH_ENTERPRISE_ONLY",
                message="Sản phẩm chỉ dành cho doanh nghiệp",
                evidence={"loai_hinh": case.loai_hinh, "doi_tuong": product.doi_tuong},
            )
        )
    elif (not is_hkd) and product.doi_tuong == "ho_kinh_doanh":
        violations.append(
            RuleViolation(
                rule_id="A1",
                code="SEGMENT_MISMATCH_HKD_ONLY",
                message="Sản phẩm chỉ dành cho hộ kinh doanh",
                evidence={"loai_hinh": case.loai_hinh, "doi_tuong": product.doi_tuong},
            )
        )
    return violations


def check_a2_credit_and_overdue(
    case: CaseProfile, product: FinancingProduct
) -> list[RuleViolation]:
    """Rule A2: Active overdue debt (no_qua_han = 1) or CIC group exceeding cic_toi_da."""
    violations: list[RuleViolation] = []
    if case.no_qua_han:
        violations.append(
            RuleViolation(
                rule_id="A2",
                code="OVERDUE_DEBT",
                message="Đang có nợ quá hạn - kênh không nhận hồ sơ mới",
                evidence={"no_qua_han": case.no_qua_han},
            )
        )
    if case.nhom_no_cic > product.cic_toi_da:
        violations.append(
            RuleViolation(
                rule_id="A2",
                code="CIC_EXCEEDED",
                message=f"Nhóm nợ CIC {case.nhom_no_cic} vượt trần {product.cic_toi_da}",
                evidence={
                    "nhom_no_cic": case.nhom_no_cic,
                    "cic_toi_da": product.cic_toi_da,
                },
            )
        )
    return violations


def check_a3_tenure(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A3: Operating time below minimum months or minimum years."""
    if (
        case.so_thang_hoat_dong < product.so_thang_hoat_dong_toi_thieu
        or case.so_nam_hoat_dong < product.so_nam_hoat_dong_toi_thieu
    ):
        return [
            RuleViolation(
                rule_id="A3",
                code="INSUFFICIENT_TENURE",
                message="Chưa đủ số tháng hoạt động",
                evidence={
                    "so_thang_hoat_dong": case.so_thang_hoat_dong,
                    "so_thang_hoat_dong_toi_thieu": product.so_thang_hoat_dong_toi_thieu,
                    "so_nam_hoat_dong": case.so_nam_hoat_dong,
                    "so_nam_hoat_dong_toi_thieu": product.so_nam_hoat_dong_toi_thieu,
                },
            )
        ]
    return []


def check_a4_revenue(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A4: 12-month revenue below doanh_thu_toi_thieu_vnd."""
    if case.doanh_thu_12_thang_vnd < product.doanh_thu_toi_thieu_vnd:
        return [
            RuleViolation(
                rule_id="A4",
                code="REVENUE_BELOW_MIN",
                message="Doanh thu 12 tháng dưới mức tối thiểu",
                evidence={
                    "doanh_thu_12_thang_vnd": case.doanh_thu_12_thang_vnd,
                    "doanh_thu_toi_thieu_vnd": product.doanh_thu_toi_thieu_vnd,
                },
            )
        ]
    return []


def check_a5_industry(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A5: Industry code not in product's allowed nganh_ap_dung."""
    allowed = product.allowed_industries
    if allowed and case.ma_nganh not in allowed:
        return [
            RuleViolation(
                rule_id="A5",
                code="INDUSTRY_NOT_ELIGIBLE",
                message="Sản phẩm không áp dụng cho ngành này",
                evidence={
                    "ma_nganh": case.ma_nganh,
                    "nganh_ap_dung": product.nganh_ap_dung,
                },
            )
        ]
    return []


def check_a6_product_specific(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A6: P-VPB-OD-HDDT requires e-invoicing; P-VPB-LIMIT requires VPBank as main bank."""
    if product.ma_san_pham == "P-VPB-OD-HDDT" and not case.co_hoa_don_dien_tu:
        return [
            RuleViolation(
                rule_id="A6",
                code="MISSING_E_INVOICE",
                message="Chưa dùng hóa đơn điện tử",
                evidence={
                    "ma_san_pham": product.ma_san_pham,
                    "co_hoa_don_dien_tu": case.co_hoa_don_dien_tu,
                },
            )
        ]
    if product.ma_san_pham == "P-VPB-LIMIT" and case.ngan_hang_chinh != "VPBank":
        return [
            RuleViolation(
                rule_id="A6",
                code="MAIN_BANK_NOT_VPBANK",
                message="Ngân hàng giao dịch chính không phải VPBank",
                evidence={
                    "ma_san_pham": product.ma_san_pham,
                    "ngan_hang_chinh": case.ngan_hang_chinh,
                },
            )
        ]
    return []


def check_a7_supply_chain(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A7: Supply-chain finance programme required by product but not present."""
    if product.yeu_cau_chuong_trinh_scf and not case.co_chuong_trinh_chuoi:
        return [
            RuleViolation(
                rule_id="A7",
                code="NO_SCF_PROGRAM",
                message="Người mua chưa mở chương trình tài trợ chuỗi",
                evidence={
                    "yeu_cau_chuong_trinh_scf": product.yeu_cau_chuong_trinh_scf,
                    "co_chuong_trinh_chuoi": case.co_chuong_trinh_chuoi,
                },
            )
        ]
    return []


def check_a8_collateral(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A8: Required collateral type (hard collateral, inventory, or agricultural assets)."""
    req = product.yeu_cau_tsbd
    if req == "cung" and not _has_hard_collateral(case):
        return [
            RuleViolation(
                rule_id="A8",
                code="MISSING_HARD_COLLATERAL",
                message="Thiếu tài sản bảo đảm cứng",
                evidence={
                    "yeu_cau_tsbd": req,
                    "loai_tsbd": case.loai_tsbd,
                    "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd,
                },
            )
        ]
    if req == "hang_ton" and not _has_inventory_or_hard(case):
        return [
            RuleViolation(
                rule_id="A8",
                code="MISSING_INVENTORY_OR_COLLATERAL",
                message="Không có hàng tồn hoặc tài sản mà sản phẩm nhận",
                evidence={
                    "yeu_cau_tsbd": req,
                    "loai_tsbd": case.loai_tsbd,
                    "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd,
                },
            )
        ]
    if req == "dat_nong_nghiep" and not _has_agricultural_asset(case):
        return [
            RuleViolation(
                rule_id="A8",
                code="MISSING_AGRI_ASSETS",
                message="Không có tài sản nông nghiệp phù hợp",
                evidence={
                    "yeu_cau_tsbd": req,
                    "loai_tsbd": case.loai_tsbd,
                    "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd,
                },
            )
        ]
    return []


def check_a9_funding_source(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A9: Matching funding source & marketplace factoring/unsecured exclusion."""
    src = product.nguon_tai_san
    if src == "tin_chap":
        if case.doanh_thu_san_cho_ve_vnd > 0:
            return [
                RuleViolation(
                    rule_id="A9",
                    code="UNSECURED_BLOCKED_BY_MARKETPLACE",
                    message=(
                        "Doanh thu sàn đang bị giữ nên dùng kênh ứng doanh thu sàn, "
                        "không dùng tín chấp chung"
                    ),
                    evidence={
                        "nguon_tai_san": src,
                        "doanh_thu_san_cho_ve_vnd": case.doanh_thu_san_cho_ve_vnd,
                    },
                )
            ]
        return []

    if src == "tin_chap_co_dieu_kien":
        return []

    source_checks: dict[str, tuple[bool, dict[str, int | bool | str]]] = {
        "han_muc_hien_huu": (
            case.han_muc_chua_dung_vnd > 0,
            {"han_muc_chua_dung_vnd": case.han_muc_chua_dung_vnd},
        ),
        "khoan_phai_thu": (
            case.cong_no_xac_nhan_vnd > 0,
            {
                "cong_no_xac_nhan_vnd": case.cong_no_xac_nhan_vnd,
                "doanh_thu_san_cho_ve_vnd": case.doanh_thu_san_cho_ve_vnd,
            },
        ),
        "don_hang": (
            case.chi_phi_don_hang_vnd > 0,
            {"chi_phi_don_hang_vnd": case.chi_phi_don_hang_vnd},
        ),
        "chuoi_cung_ung": (
            case.cong_no_xac_nhan_vnd > 0,
            {"cong_no_xac_nhan_vnd": case.cong_no_xac_nhan_vnd},
        ),
        "chung_tu_xuat": (
            case.co_bo_chung_tu_xuat and case.chung_tu_xuat_vnd > 0,
            {
                "co_bo_chung_tu_xuat": case.co_bo_chung_tu_xuat,
                "chung_tu_xuat_vnd": case.chung_tu_xuat_vnd,
            },
        ),
        "san_tmdt": (
            case.doanh_thu_san_cho_ve_vnd > 0,
            {"doanh_thu_san_cho_ve_vnd": case.doanh_thu_san_cho_ve_vnd},
        ),
        "tsbd_cung": (
            _has_hard_collateral(case),
            {"loai_tsbd": case.loai_tsbd, "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd},
        ),
        "hang_ton_hoac_tsbd": (
            _has_inventory_or_hard(case),
            {"loai_tsbd": case.loai_tsbd, "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd},
        ),
        "nong_san": (
            _has_agricultural_asset(case),
            {"loai_tsbd": case.loai_tsbd, "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd},
        ),
    }

    matched, evidence = source_checks.get(src, (False, {}))
    if not matched:
        return [
            RuleViolation(
                rule_id="A9",
                code="NO_MATCHING_FUNDING_SOURCE",
                message="Không có nguồn tài trợ phù hợp với sản phẩm",
                evidence={"nguon_tai_san": src, **evidence},
            )
        ]
    return []


def check_a10_vpb_rev(case: CaseProfile, product: FinancingProduct) -> list[RuleViolation]:
    """Rule A10: P-VPB-REV requires hard/inventory collateral OR (CIC 1 and revenue >= 20B)."""
    if product.ma_san_pham != "P-VPB-REV":
        return []

    has_asset = _has_inventory_or_hard(case)
    unsecured_ok = (
        case.nhom_no_cic == 1 and case.doanh_thu_12_thang_vnd >= VPB_REV_UNSECURED_MIN_REVENUE_VND
    )
    if not (has_asset or unsecured_ok):
        return [
            RuleViolation(
                rule_id="A10",
                code="VPB_REV_CONDITION_NOT_MET",
                message="Chưa đủ điều kiện tín chấp hoặc chưa có tài sản cho vay tuần hoàn",
                evidence={
                    "loai_tsbd": case.loai_tsbd,
                    "gia_tri_tsbd_vnd": case.gia_tri_tsbd_vnd,
                    "nhom_no_cic": case.nhom_no_cic,
                    "doanh_thu_12_thang_vnd": case.doanh_thu_12_thang_vnd,
                    "min_unsecured_revenue_vnd": VPB_REV_UNSECURED_MIN_REVENUE_VND,
                },
            )
        ]
    return []


_ORDERED_RULES = (
    check_a1_scope_and_segment,
    check_a2_credit_and_overdue,
    check_a3_tenure,
    check_a4_revenue,
    check_a5_industry,
    check_a6_product_specific,
    check_a7_supply_chain,
    check_a8_collateral,
    check_a9_funding_source,
    check_a10_vpb_rev,
)


def compute_funding_source_and_cap(
    case: CaseProfile, product: FinancingProduct
) -> tuple[int | None, int | None]:
    """Compute traceable funding-source value and effective product cap in VND."""
    src = product.nguon_tai_san

    if product.ma_san_pham == "P-VPB-REV":
        if _has_inventory_or_hard(case):
            return case.gia_tri_tsbd_vnd, product.han_muc_toi_da_vnd
        if (
            case.nhom_no_cic == 1
            and case.doanh_thu_12_thang_vnd >= VPB_REV_UNSECURED_MIN_REVENUE_VND
        ):
            return None, VPB_REV_UNSECURED_CAP_VND
        return 0, 0

    if src == "han_muc_hien_huu":
        return case.han_muc_chua_dung_vnd, case.han_muc_chua_dung_vnd
    if src in {"khoan_phai_thu", "chuoi_cung_ung"}:
        return case.cong_no_xac_nhan_vnd, product.han_muc_toi_da_vnd
    if src == "don_hang":
        return case.chi_phi_don_hang_vnd, product.han_muc_toi_da_vnd
    if src == "chung_tu_xuat":
        val = case.chung_tu_xuat_vnd if case.co_bo_chung_tu_xuat else 0
        return val, product.han_muc_toi_da_vnd
    if src == "san_tmdt":
        return case.doanh_thu_san_cho_ve_vnd, product.han_muc_toi_da_vnd
    if src == "tsbd_cung":
        val = case.gia_tri_tsbd_vnd if _has_hard_collateral(case) else 0
        return val, product.han_muc_toi_da_vnd
    if src == "hang_ton_hoac_tsbd":
        val = case.gia_tri_tsbd_vnd if _has_inventory_or_hard(case) else 0
        return val, product.han_muc_toi_da_vnd
    if src == "nong_san":
        val = case.gia_tri_tsbd_vnd if _has_agricultural_asset(case) else 0
        return val, product.han_muc_toi_da_vnd

    return None, product.han_muc_toi_da_vnd


def evaluate_product_eligibility(
    case: CaseProfile, product: FinancingProduct
) -> ProductEligibilityResult:
    """Evaluate all 10 Appendix A rules in canonical order A1..A10 for a (case, product) pair."""
    all_violations: list[RuleViolation] = []
    for rule_fn in _ORDERED_RULES:
        all_violations.extend(rule_fn(case, product))

    eligible = len(all_violations) == 0
    first_rule_id = all_violations[0].rule_id if all_violations else None
    first_reason = all_violations[0].message if all_violations else ELIGIBLE_REASON
    source_val, effective_cap = compute_funding_source_and_cap(case, product)

    return ProductEligibilityResult(
        sme_id=case.sme_id,
        ma_san_pham=product.ma_san_pham,
        nha_cung_cap=product.nha_cung_cap,
        nhom=product.nhom,
        ten_san_pham=product.ten_san_pham,
        pham_vi_san_pham=product.pham_vi,
        eligible=eligible,
        first_rule_id=first_rule_id,
        first_reason=first_reason,
        all_violations=all_violations,
        funding_source_value_vnd=source_val,
        effective_cap_vnd=effective_cap,
    )


class AppendixARuleEngine:
    """Read-only SQLite backed evaluator for Appendix A eligibility rules."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)

    def load_case(self, sme_id: str) -> CaseProfile:
        """Load a single CaseProfile strictly by sme_id."""
        normalized_sme = sme_id.strip()
        with get_readonly_connection(self._db_path) as conn:
            row = conn.execute(
                "SELECT * FROM working_capital_cases WHERE sme_id = ? LIMIT 1",
                (normalized_sme,),
            ).fetchone()
        if row is None:
            raise SMENotFoundError(normalized_sme)
        return CaseProfile.from_row(row)

    def load_products(self) -> list[FinancingProduct]:
        """Load all financing products in deterministic order."""
        with get_readonly_connection(self._db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM financing_products ORDER BY rowid ASC, ma_san_pham ASC"
            ).fetchall()
        return [FinancingProduct.from_row(r) for r in rows]

    def evaluate_pair(self, sme_id: str, ma_san_pham: str) -> ProductEligibilityResult:
        """Evaluate a single (sme_id, ma_san_pham) pair."""
        case = self.load_case(sme_id)
        normalized_product = ma_san_pham.strip()
        with get_readonly_connection(self._db_path) as conn:
            row = conn.execute(
                "SELECT * FROM financing_products WHERE ma_san_pham = ? LIMIT 1",
                (normalized_product,),
            ).fetchone()
        if row is None:
            raise ProductNotFoundError(normalized_product)
        product = FinancingProduct.from_row(row)
        return evaluate_product_eligibility(case, product)

    def evaluate_case(
        self,
        sme_id: str,
        *,
        include_out_of_scope: bool = False,
        consent_id: str | None = None,
    ) -> CaseEligibilitySummary:
        """Evaluate eligibility of sme_id across all products in advisory scope."""
        case = self.load_case(sme_id)
        products = self.load_products()

        eligible_products: list[ProductEligibilityResult] = []
        ineligible_products: list[ProductEligibilityResult] = []
        out_of_scope_products: list[ProductEligibilityResult] = []
        product_ids: list[str] = []

        for product in products:
            product_ids.append(product.ma_san_pham)
            result = evaluate_product_eligibility(case, product)
            if not is_product_in_advisory_scope(case, product):
                if include_out_of_scope:
                    out_of_scope_products.append(result)
                continue

            if result.eligible:
                eligible_products.append(result)
            else:
                ineligible_products.append(result)

        vpbank_eligible = [r.ma_san_pham for r in eligible_products if r.nha_cung_cap == "VPBank"]
        closest_vpbank_blocker: ProductEligibilityResult | None = None
        if not vpbank_eligible:
            vpbank_ineligible = [r for r in ineligible_products if r.nha_cung_cap == "VPBank"]
            if vpbank_ineligible:
                vpbank_ineligible.sort(
                    key=lambda r: (
                        len(r.all_violations),
                        0 if r.ma_san_pham == "P-VPB-REV" else 1,
                        r.ma_san_pham,
                    )
                )
                closest_vpbank_blocker = vpbank_ineligible[0]

        return CaseEligibilitySummary(
            consent_id=consent_id,
            sme_id=case.sme_id,
            pham_vi_tu_van=case.pham_vi_tu_van,
            loai_hinh=case.loai_hinh,
            in_scope_total=len(eligible_products) + len(ineligible_products),
            eligible_count=len(eligible_products),
            ineligible_count=len(ineligible_products),
            eligible_products=eligible_products,
            ineligible_products=ineligible_products,
            out_of_scope_products=out_of_scope_products,
            vpbank_eligible_products=vpbank_eligible,
            closest_vpbank_blocker=closest_vpbank_blocker,
            provenance=Provenance(
                source_system="appendix_a_rule_engine",
                source_tables=["working_capital_cases", "financing_products"],
                record_ids=[case.case_id, *product_ids],
                query_sme_id=case.sme_id,
            ),
        )
