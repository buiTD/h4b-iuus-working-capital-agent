"""Boundary and rule-precedence tests for all 10 Appendix A conditions (A1-A10)."""

from __future__ import annotations

from app.rules.appendix_a import (
    ELIGIBLE_REASON,
    VPB_REV_UNSECURED_CAP_VND,
    evaluate_product_eligibility,
)
from app.rules.models import CaseProfile, FinancingProduct


def _make_case(**overrides: object) -> CaseProfile:
    base: dict[str, object] = {
        "case_id": "SME_BASE",
        "sme_id": "SME_BASE",
        "loai_hinh": "TNHH",
        "ma_nganh": "phan_phoi_fmcg",
        "nganh": "Phân phối hàng tiêu dùng",
        "pham_vi_tu_van": "thi_truong",
        "so_nam_hoat_dong": 5,
        "so_thang_hoat_dong": 60,
        "co_hoa_don_dien_tu": True,
        "doanh_thu_12_thang_vnd": 25_000_000_000,
        "nhom_no_cic": 1,
        "no_qua_han": False,
        "ngan_hang_chinh": "VPBank",
        "han_muc_chua_dung_vnd": 500_000_000,
        "loai_tsbd": "khong",
        "gia_tri_tsbd_vnd": 0,
        "cong_no_xac_nhan_vnd": 1_000_000_000,
        "doanh_thu_san_cho_ve_vnd": 0,
        "chi_phi_don_hang_vnd": 800_000_000,
        "chung_tu_xuat_vnd": 600_000_000,
        "co_chuong_trinh_chuoi": True,
        "co_bo_chung_tu_xuat": True,
    }
    base.update(overrides)
    return CaseProfile(**base)


def _make_product(**overrides: object) -> FinancingProduct:
    base: dict[str, object] = {
        "ma_san_pham": "P-TEST",
        "nha_cung_cap": "VPBank",
        "nhom": "vay_von_luu_dong",
        "ten_san_pham": "Sản phẩm kiểm thử",
        "han_muc_toi_da_vnd": 5_000_000_000,
        "ty_le_ung_truoc": 1.0,
        "nguon_tai_san": "tin_chap",
        "cic_toi_da": 2,
        "so_nam_hoat_dong_toi_thieu": 2,
        "so_thang_hoat_dong_toi_thieu": 24,
        "doanh_thu_toi_thieu_vnd": 5_000_000_000,
        "yeu_cau_tsbd": "khong",
        "nganh_ap_dung": "all",
        "yeu_cau_chuong_trinh_scf": False,
        "pham_vi": "thi_truong",
        "doi_tuong": "doanh_nghiep",
    }
    base.update(overrides)
    return FinancingProduct(**base)


def test_a1_scope_and_segment_boundaries() -> None:
    market_case = _make_case(pham_vi_tu_van="thi_truong")
    vpb_only_prod = _make_product(pham_vi="tu_van_vpbank", nha_cung_cap="VPBank")
    res_scope = evaluate_product_eligibility(market_case, vpb_only_prod)
    assert res_scope.eligible is False
    assert res_scope.first_rule_id == "A1"

    vpb_case = _make_case(pham_vi_tu_van="chi_vpbank")
    other_bank_prod = _make_product(pham_vi="thi_truong", nha_cung_cap="Vietcombank")
    assert evaluate_product_eligibility(vpb_case, other_bank_prod).first_rule_id == "A1"

    hkd_case = _make_case(pham_vi_tu_van="chi_vpbank", loai_hinh="Hộ kinh doanh")
    corp_prod = _make_product(pham_vi="tu_van_vpbank", doi_tuong="doanh_nghiep")
    assert evaluate_product_eligibility(hkd_case, corp_prod).first_rule_id == "A1"

    hkd_prod = _make_product(pham_vi="tu_van_vpbank", doi_tuong="ho_kinh_doanh")
    assert evaluate_product_eligibility(vpb_case, hkd_prod).first_rule_id == "A1"
    assert evaluate_product_eligibility(hkd_case, hkd_prod).eligible is True


def test_a2_cic_group_and_overdue_boundaries() -> None:
    prod = _make_product(cic_toi_da=2)
    assert evaluate_product_eligibility(_make_case(nhom_no_cic=2), prod).eligible is True

    res_cic = evaluate_product_eligibility(_make_case(nhom_no_cic=3), prod)
    assert res_cic.eligible is False
    assert res_cic.first_rule_id == "A2"

    res_overdue = evaluate_product_eligibility(_make_case(nhom_no_cic=1, no_qua_han=True), prod)
    assert res_overdue.eligible is False
    assert res_overdue.first_rule_id == "A2"


def test_a3_tenure_months_and_years_boundaries() -> None:
    prod = _make_product(so_thang_hoat_dong_toi_thieu=24, so_nam_hoat_dong_toi_thieu=2)
    assert (
        evaluate_product_eligibility(
            _make_case(so_thang_hoat_dong=24, so_nam_hoat_dong=2), prod
        ).eligible
        is True
    )
    assert (
        evaluate_product_eligibility(
            _make_case(so_thang_hoat_dong=23, so_nam_hoat_dong=2), prod
        ).first_rule_id
        == "A3"
    )
    assert (
        evaluate_product_eligibility(
            _make_case(so_thang_hoat_dong=24, so_nam_hoat_dong=1), prod
        ).first_rule_id
        == "A3"
    )


def test_a4_revenue_boundary() -> None:
    prod = _make_product(doanh_thu_toi_thieu_vnd=8_000_000_000)
    assert (
        evaluate_product_eligibility(
            _make_case(doanh_thu_12_thang_vnd=8_000_000_000), prod
        ).eligible
        is True
    )
    res = evaluate_product_eligibility(_make_case(doanh_thu_12_thang_vnd=7_999_999_999), prod)
    assert res.eligible is False
    assert res.first_rule_id == "A4"


def test_a5_industry_pipe_list_boundary() -> None:
    prod = _make_product(nganh_ap_dung="duoc_phan_phoi|f_and_b|nong_san")
    assert evaluate_product_eligibility(_make_case(ma_nganh="f_and_b"), prod).eligible is True
    res = evaluate_product_eligibility(_make_case(ma_nganh="co_khi"), prod)
    assert res.eligible is False
    assert res.first_rule_id == "A5"


def test_a6_hddt_and_vpb_limit_main_bank() -> None:
    vpb_case = _make_case(pham_vi_tu_van="chi_vpbank")

    hddt_prod = _make_product(ma_san_pham="P-VPB-OD-HDDT", pham_vi="tu_van_vpbank", doi_tuong="all")
    assert evaluate_product_eligibility(vpb_case, hddt_prod).eligible is True
    assert (
        evaluate_product_eligibility(
            _make_case(pham_vi_tu_van="chi_vpbank", co_hoa_don_dien_tu=False), hddt_prod
        ).first_rule_id
        == "A6"
    )

    limit_prod = _make_product(
        ma_san_pham="P-VPB-LIMIT",
        pham_vi="tu_van_vpbank",
        doi_tuong="all",
        nguon_tai_san="han_muc_hien_huu",
        han_muc_toi_da_vnd=0,
    )
    ok_res = evaluate_product_eligibility(vpb_case, limit_prod)
    assert ok_res.eligible is True
    assert ok_res.effective_cap_vnd == 500_000_000

    non_vpb_bank = _make_case(pham_vi_tu_van="chi_vpbank", ngan_hang_chinh="Vietcombank")
    fail_res = evaluate_product_eligibility(non_vpb_bank, limit_prod)
    assert fail_res.eligible is False
    assert fail_res.first_rule_id == "A6"


def test_a7_supply_chain_programme_boundary() -> None:
    scf_prod = _make_product(yeu_cau_chuong_trinh_scf=True, nguon_tai_san="chuoi_cung_ung")
    assert evaluate_product_eligibility(_make_case(co_chuong_trinh_chuoi=True), scf_prod).eligible
    res = evaluate_product_eligibility(_make_case(co_chuong_trinh_chuoi=False), scf_prod)
    assert res.eligible is False
    assert res.first_rule_id == "A7"


def test_a8_collateral_and_agricultural_asset_boundaries() -> None:
    hard_prod = _make_product(yeu_cau_tsbd="cung", nguon_tai_san="tsbd_cung")
    assert (
        evaluate_product_eligibility(
            _make_case(loai_tsbd="bat_dong_san", gia_tri_tsbd_vnd=1_000_000_000), hard_prod
        ).eligible
        is True
    )
    assert (
        evaluate_product_eligibility(
            _make_case(loai_tsbd="hang_ton", gia_tri_tsbd_vnd=1_000_000_000), hard_prod
        ).first_rule_id
        == "A8"
    )

    inv_prod = _make_product(yeu_cau_tsbd="hang_ton", nguon_tai_san="hang_ton_hoac_tsbd")
    assert (
        evaluate_product_eligibility(
            _make_case(loai_tsbd="hang_ton", gia_tri_tsbd_vnd=1_000_000_000), inv_prod
        ).eligible
        is True
    )
    assert (
        evaluate_product_eligibility(
            _make_case(loai_tsbd="khong", gia_tri_tsbd_vnd=0), inv_prod
        ).first_rule_id
        == "A8"
    )

    agri_prod = _make_product(
        yeu_cau_tsbd="dat_nong_nghiep", nguon_tai_san="nong_san", nganh_ap_dung="nong_san"
    )
    for asset_type in ("dat_nong_nghiep", "kho_nong_san"):
        assert (
            evaluate_product_eligibility(
                _make_case(ma_nganh="nong_san", loai_tsbd=asset_type, gia_tri_tsbd_vnd=500_000_000),
                agri_prod,
            ).eligible
            is True
        )
    assert (
        evaluate_product_eligibility(
            _make_case(ma_nganh="nong_san", loai_tsbd="hang_ton", gia_tri_tsbd_vnd=500_000_000),
            agri_prod,
        ).first_rule_id
        == "A8"
    )


def test_a9_funding_source_and_marketplace_exclusions() -> None:
    factoring = _make_product(nguon_tai_san="khoan_phai_thu")
    # Marketplace pending revenue must NOT satisfy bank factoring
    case_ecom_only = _make_case(cong_no_xac_nhan_vnd=0, doanh_thu_san_cho_ve_vnd=2_000_000_000)
    res_fact = evaluate_product_eligibility(case_ecom_only, factoring)
    assert res_fact.eligible is False
    assert res_fact.first_rule_id == "A9"

    # Marketplace pending revenue blocks general unsecured products (tin_chap)
    unsecured = _make_product(nguon_tai_san="tin_chap")
    res_unsec = evaluate_product_eligibility(case_ecom_only, unsecured)
    assert res_unsec.eligible is False
    assert res_unsec.first_rule_id == "A9"
    assert "doanh thu sàn" in res_unsec.first_reason.lower()

    # Export docs require both co_bo_chung_tu_xuat=True AND chung_tu_xuat_vnd > 0
    exp_prod = _make_product(nguon_tai_san="chung_tu_xuat")
    assert (
        evaluate_product_eligibility(
            _make_case(co_bo_chung_tu_xuat=False, chung_tu_xuat_vnd=500_000_000), exp_prod
        ).first_rule_id
        == "A9"
    )
    assert (
        evaluate_product_eligibility(
            _make_case(co_bo_chung_tu_xuat=True, chung_tu_xuat_vnd=500_000_000), exp_prod
        ).eligible
        is True
    )


def test_a10_vpb_rev_boundaries_and_cap() -> None:
    rev_prod = _make_product(
        ma_san_pham="P-VPB-REV",
        nguon_tai_san="tin_chap_co_dieu_kien",
        yeu_cau_tsbd="tuy_chon",
        han_muc_toi_da_vnd=8_000_000_000,
    )

    # Exactly 20B + CIC 1 without collateral -> eligible with 2B unsecured cap
    res_20b = evaluate_product_eligibility(
        _make_case(nhom_no_cic=1, doanh_thu_12_thang_vnd=20_000_000_000, loai_tsbd="khong"),
        rev_prod,
    )
    assert res_20b.eligible is True
    assert res_20b.first_reason == ELIGIBLE_REASON
    assert res_20b.effective_cap_vnd == VPB_REV_UNSECURED_CAP_VND

    # 19,999,999,999 without collateral -> blocked by A10
    res_below = evaluate_product_eligibility(
        _make_case(nhom_no_cic=1, doanh_thu_12_thang_vnd=19_999_999_999, loai_tsbd="khong"),
        rev_prod,
    )
    assert res_below.eligible is False
    assert res_below.first_rule_id == "A10"

    # CIC 2 with 25B but no collateral -> blocked by A10
    res_cic2 = evaluate_product_eligibility(
        _make_case(nhom_no_cic=2, doanh_thu_12_thang_vnd=25_000_000_000, loai_tsbd="khong"),
        rev_prod,
    )
    assert res_cic2.eligible is False
    assert res_cic2.first_rule_id == "A10"

    # CIC 2 with hang_ton collateral -> eligible with full 8B catalog cap
    res_asset = evaluate_product_eligibility(
        _make_case(
            nhom_no_cic=2,
            doanh_thu_12_thang_vnd=10_000_000_000,
            loai_tsbd="hang_ton",
            gia_tri_tsbd_vnd=3_000_000_000,
        ),
        rev_prod,
    )
    assert res_asset.eligible is True
    assert res_asset.effective_cap_vnd == 8_000_000_000


def test_multi_violation_preserves_canonical_first_rule_id() -> None:
    # Violates A2 (overdue), A3 (tenure), A4 (revenue), A8 (collateral)
    bad_case = _make_case(
        no_qua_han=True,
        so_thang_hoat_dong=6,
        so_nam_hoat_dong=0,
        doanh_thu_12_thang_vnd=100_000_000,
        loai_tsbd="khong",
    )
    prod = _make_product(yeu_cau_tsbd="cung", nguon_tai_san="tsbd_cung")
    res = evaluate_product_eligibility(bad_case, prod)
    assert res.eligible is False
    assert res.first_rule_id == "A2"
    assert [v.rule_id for v in res.all_violations] == ["A2", "A3", "A4", "A8", "A9"]
