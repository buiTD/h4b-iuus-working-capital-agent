"""Pytest fixtures providing an isolated synthetic SQLite DB and FastAPI TestClient."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.consent import ConsentStore

SCHEMA_SQL = """
CREATE TABLE working_capital_cases (
    case_id TEXT,
    sme_id TEXT,
    ngay_danh_gia TEXT,
    ten_doanh_nghiep TEXT,
    ma_so_thue_gia_lap TEXT,
    loai_hinh TEXT,
    ma_nganh TEXT,
    nganh TEXT,
    tinh_thanh TEXT,
    nam_thanh_lap TEXT,
    so_nam_hoat_dong TEXT,
    so_thang_hoat_dong TEXT,
    pham_vi_tu_van TEXT,
    co_hoa_don_dien_tu TEXT,
    so_nhan_su TEXT,
    doanh_thu_12_thang_vnd TEXT,
    loi_nhuan_gop_pct TEXT,
    chi_phi_van_hanh_tren_doanh_thu TEXT,
    chi_phi_van_hanh_thang_vnd TEXT,
    ngan_sach_doanh_thu_thang_vnd TEXT,
    tien_kha_dung_vnd TEXT,
    so_du_so_sach_vnd TEXT,
    nhom_no_cic TEXT,
    no_qua_han TEXT,
    ngan_hang_chinh TEXT,
    du_no_hien_huu_vnd TEXT,
    han_muc_tong_vnd TEXT,
    han_muc_chua_dung_vnd TEXT,
    lai_suat_han_muc_hien_huu TEXT,
    loai_tsbd TEXT,
    gia_tri_tsbd_vnd TEXT,
    ngay_thu_vu_du_kien TEXT,
    cong_no_xac_nhan_vnd TEXT,
    doanh_thu_san_cho_ve_vnd TEXT,
    chi_phi_don_hang_vnd TEXT,
    chung_tu_xuat_vnd TEXT,
    co_chuong_trinh_chuoi TEXT,
    co_bo_chung_tu_xuat TEXT,
    so_ngay_co_the_tu_xoay TEXT,
    ngay_chi_trong_yeu TEXT
);

CREATE TABLE bank_accounts (
    account_id TEXT,
    sme_id TEXT,
    ngan_hang TEXT,
    so_tai_khoan_gia_lap TEXT,
    loai_tai_khoan TEXT,
    loai_tien TEXT,
    ngay_dau_ky TEXT,
    so_du_dau_ky_vnd TEXT,
    so_du_so_sach_vnd TEXT,
    so_du_kha_dung_vnd TEXT,
    giao_dich_cho_xu_ly_vnd TEXT,
    ngay_sao_ke TEXT,
    ty_gia_quy_doi_minh_hoa TEXT,
    ghi_chu TEXT
);

CREATE TABLE bank_transactions (
    txn_id TEXT,
    sme_id TEXT,
    account_id TEXT,
    ngay TEXT,
    huong TEXT,
    so_tien_vnd TEXT,
    loai TEXT,
    doi_tac TEXT,
    noi_dung TEXT,
    trang_thai TEXT,
    kenh TEXT
);

CREATE TABLE accounts_receivable (
    invoice_id TEXT,
    sme_id TEXT,
    customer_id TEXT,
    ten_khach_hang TEXT,
    phan_loai_khach TEXT,
    ngay_hoa_don TEXT,
    han_thanh_toan TEXT,
    ngay_thu_du_kien TEXT,
    gia_tri_vnd TEXT,
    da_thu_vnd TEXT,
    con_lai_vnd TEXT,
    trang_thai TEXT,
    xac_nhan_cong_no TEXT,
    ngoai_te TEXT,
    bo_chung_tu_xuat TEXT,
    gia_tri_ngoai_te TEXT,
    ty_gia_quy_doi TEXT
);

CREATE TABLE accounts_payable (
    bill_id TEXT,
    sme_id TEXT,
    supplier_id TEXT,
    ten_nha_cung_cap TEXT,
    ngay_hoa_don TEXT,
    han_thanh_toan TEXT,
    gia_tri_vnd TEXT,
    da_tra_vnd TEXT,
    con_lai_vnd TEXT,
    trang_thai TEXT
);

CREATE TABLE credit_file_items (
    sme_id TEXT,
    ma_ho_so TEXT,
    ten_ho_so TEXT,
    trang_thai TEXT
);

CREATE TABLE financing_products (
    ma_san_pham TEXT,
    nha_cung_cap TEXT,
    nhom TEXT,
    ten_san_pham TEXT
);

CREATE TABLE weekly_cashflow_forecast (
    sme_id TEXT,
    tuan TEXT,
    cua_so TEXT,
    ngay_bat_dau TEXT,
    ngay_ket_thuc TEXT,
    so_du_dau_vnd TEXT,
    thu_ky_vong_vnd TEXT,
    chi_ky_vong_vnd TEXT,
    so_du_cuoi_vnd TEXT
);
"""


def _seed_fixture_data(conn: sqlite3.Connection) -> None:
    cases = [
        (
            "SME_TRADING",
            "SME_TRADING",
            "2026-12-03",
            "Công ty TNHH Thương mại An Bình",
            "SYN0000101",
            "TNHH",
            "phan_phoi_fmcg",
            "Phân phối hàng tiêu dùng",
            "TP.HCM",
            "2016",
            "10",
            "120",
            "thi_truong",
            "1",
            "45",
            "40000000000",
            "0.22",
            "0.14",
            "466667000",
            "3333333000",
            "650000000",
            "650000000",
            "1",
            "0",
            "Vietcombank",
            "1800000000",
            "2000000000",
            "200000000",
            "0.105",
            "hang_ton",
            "3500000000",
            "",
            "900000000",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "2026-12-20",
        ),
        (
            "SME_USD_OVERDUE",
            "SME_USD_OVERDUE",
            "2026-12-03",
            "Công ty CP Xuất khẩu & TMĐT Sao Mai",
            "SYN0000202",
            "CP",
            "ban_le_tmdt",
            "Bán lẻ TMĐT",
            "Hà Nội",
            "2020",
            "6",
            "72",
            "chi_vpbank",
            "1",
            "30",
            "18000000000",
            "0.25",
            "0.20",
            "300000000",
            "1500000000",
            "220000000",
            "220000000",
            "4",
            "1",
            "VPBank",
            "950000000",
            "1000000000",
            "50000000",
            "0.13",
            "khong",
            "0",
            "",
            "0",
            "420000000",
            "0",
            "300000000",
            "0",
            "1",
            "7",
            "2026-12-12",
        ),
        (
            "SME_HKD",
            "SME_HKD",
            "2026-12-03",
            "Hộ kinh doanh Minh Phát",
            "SYN0001301",
            "Hộ kinh doanh",
            "f_and_b",
            "Ẩm thực và đồ uống",
            "Đà Nẵng",
            "2025",
            "1",
            "14",
            "chi_vpbank",
            "0",
            "8",
            "1800000000",
            "0.45",
            "0.30",
            "45000000",
            "150000000",
            "90000000",
            "90000000",
            "1",
            "0",
            "VPBank",
            "0",
            "0",
            "0",
            "0.0",
            "khong",
            "0",
            "",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "0",
            "2026-12-15",
        ),
    ]
    conn.executemany(
        f"INSERT INTO working_capital_cases VALUES ({','.join(['?'] * 40)})",
        cases,
    )

    accounts = [
        (
            "TK-TRADING-VND",
            "SME_TRADING",
            "Vietcombank",
            "880010101",
            "thanh_toan",
            "VND",
            "2025-12-01",
            "500000000",
            "650000000",
            "650000000",
            "0",
            "2026-12-03",
            "",
            "",
        ),
        (
            "TK-USD-VND",
            "SME_USD_OVERDUE",
            "VPBank",
            "880020201",
            "thanh_toan",
            "VND",
            "2025-12-01",
            "300000000",
            "220000000",
            "220000000",
            "0",
            "2026-12-03",
            "",
            "",
        ),
        (
            "TK-USD-FX",
            "SME_USD_OVERDUE",
            "VPBank",
            "880020202",
            "thanh_toan_ngoai_te",
            "USD",
            "",
            "",
            "8000",
            "8000",
            "0",
            "2026-12-03",
            "25400",
            "Số dư USD không được tự động cộng vào dự báo VND.",
        ),
        (
            "TK-HKD-VND",
            "SME_HKD",
            "VPBank",
            "880130101",
            "thanh_toan",
            "VND",
            "2025-12-01",
            "60000000",
            "90000000",
            "90000000",
            "0",
            "2026-12-03",
            "",
            "",
        ),
    ]
    conn.executemany(
        f"INSERT INTO bank_accounts VALUES ({','.join(['?'] * 14)})",
        accounts,
    )

    txns = [
        # SME_TRADING: 500M + 400M - 200M - 50M = 650M
        (
            "TX-T-1",
            "SME_TRADING",
            "TK-TRADING-VND",
            "2026-10-01",
            "ghi_co",
            "400000000",
            "thu_khach_hang",
            "Siêu thị A (MST SYN0000999)",
            "Thu tiền MST SYN0000999 qua TK 880999888",
            "thanh_cong",
            "chuyen_khoan",
        ),
        (
            "TX-T-2",
            "SME_TRADING",
            "TK-TRADING-VND",
            "2026-11-15",
            "ghi_no",
            "200000000",
            "chi_nha_cung_cap",
            "NCC B",
            "Thanh toán hàng hóa",
            "thanh_cong",
            "chuyen_khoan",
        ),
        (
            "TX-T-3",
            "SME_TRADING",
            "TK-TRADING-VND",
            "2026-11-28",
            "ghi_no",
            "50000000",
            "chi_lai_vay",
            "Vietcombank",
            "Trả lãi vay tháng 11",
            "thanh_cong",
            "chuyen_khoan",
        ),
        # SME_USD_OVERDUE: 300M + 200M - 180M - 100M (rut_von_chu) = 220M
        (
            "TX-U-1",
            "SME_USD_OVERDUE",
            "TK-USD-VND",
            "2026-09-10",
            "ghi_co",
            "200000000",
            "thu_khach_hang",
            "Sàn TMĐT",
            "Tiền về từ sàn",
            "thanh_cong",
            "chuyen_khoan",
        ),
        (
            "TX-U-2",
            "SME_USD_OVERDUE",
            "TK-USD-VND",
            "2026-10-20",
            "ghi_no",
            "180000000",
            "chi_luong",
            "Nhân viên",
            "Chi lương tháng 10",
            "thanh_cong",
            "chuyen_khoan",
        ),
        (
            "TX-U-3",
            "SME_USD_OVERDUE",
            "TK-USD-VND",
            "2026-11-25",
            "ghi_no",
            "100000000",
            "rut_von_chu",
            "Chủ sở hữu",
            "Rút vốn chủ cân đối lịch sử",
            "thanh_cong",
            "chuyen_khoan",
        ),
        # SME_HKD: 60M + 80M - 50M = 90M
        (
            "TX-H-1",
            "SME_HKD",
            "TK-HKD-VND",
            "2026-11-01",
            "ghi_co",
            "80000000",
            "thu_khach_hang",
            "Khách lẻ",
            "Doanh thu tháng 11",
            "thanh_cong",
            "chuyen_khoan",
        ),
        (
            "TX-H-2",
            "SME_HKD",
            "TK-HKD-VND",
            "2026-11-20",
            "ghi_no",
            "50000000",
            "chi_mat_bang",
            "Chủ nhà",
            "Tiền thuê mặt bằng",
            "thanh_cong",
            "chuyen_khoan",
        ),
    ]
    conn.executemany(
        f"INSERT INTO bank_transactions VALUES ({','.join(['?'] * 11)})",
        txns,
    )

    receivables = [
        (
            "AR-T-1",
            "SME_TRADING",
            "KH-T-1",
            "Siêu thị lớn 01",
            "sieu_thi",
            "2026-10-15",
            "2026-12-18",
            "2026-12-22",
            "900000000",
            "0",
            "900000000",
            "chua_den_han",
            "1",
            "VND",
            "0",
            "",
            "",
        ),
        (
            "AR-T-2",
            "SME_TRADING",
            "KH-T-2",
            "Đại lý 02",
            "dai_ly_sme",
            "2026-09-01",
            "2026-11-01",
            "2026-12-05",
            "250000000",
            "50000000",
            "200000000",
            "qua_han",
            "0",
            "VND",
            "0",
            "",
            "",
        ),
        (
            "AR-T-3",
            "SME_TRADING",
            "KH-T-3",
            "Nhà máy 03",
            "nha_may",
            "2026-08-01",
            "2026-09-01",
            "2026-09-01",
            "300000000",
            "300000000",
            "0",
            "da_thu",
            "1",
            "VND",
            "0",
            "",
            "",
        ),
        (
            "AR-U-1",
            "SME_USD_OVERDUE",
            "KH-U-1",
            "Sàn TMĐT X",
            "san_tmdt",
            "2026-11-20",
            "2026-12-10",
            "2026-12-14",
            "420000000",
            "0",
            "420000000",
            "chua_den_han",
            "1",
            "VND",
            "0",
            "",
            "",
        ),
        (
            "AR-U-2",
            "SME_USD_OVERDUE",
            "KH-U-2",
            "Importer USA",
            "nha_nhap_khau",
            "2026-11-10",
            "2026-12-25",
            "2026-12-28",
            "300000000",
            "0",
            "300000000",
            "chua_den_han",
            "0",
            "USD",
            "1",
            "11811",
            "25400",
        ),
    ]
    conn.executemany(
        f"INSERT INTO accounts_receivable VALUES ({','.join(['?'] * 17)})",
        receivables,
    )

    payables = [
        (
            "AP-T-1",
            "SME_TRADING",
            "NCC-T-1",
            "NCC Nguyên liệu 1",
            "2026-11-01",
            "2026-12-15",
            "600000000",
            "0",
            "600000000",
            "chua_den_han",
        ),
        (
            "AP-T-2",
            "SME_TRADING",
            "NCC-T-2",
            "NCC Vận chuyển",
            "2026-10-10",
            "2026-11-20",
            "150000000",
            "0",
            "150000000",
            "qua_han",
        ),
        (
            "AP-U-1",
            "SME_USD_OVERDUE",
            "NCC-U-1",
            "Xưởng gia công",
            "2026-11-05",
            "2026-12-12",
            "250000000",
            "0",
            "250000000",
            "chua_den_han",
        ),
    ]
    conn.executemany(
        f"INSERT INTO accounts_payable VALUES ({','.join(['?'] * 10)})",
        payables,
    )

    docs = [
        ("SME_TRADING", "uy_quyen_cic", "Giấy ủy quyền tra cứu CIC", "co_san"),
        ("SME_TRADING", "to_khai_thue", "Tờ khai thuế 12 tháng gần nhất", "co_san"),
        ("SME_USD_OVERDUE", "uy_quyen_cic", "Giấy ủy quyền tra cứu CIC", "thieu"),
        ("SME_USD_OVERDUE", "to_khai_thue", "Tờ khai thuế 12 tháng gần nhất", "co_san"),
        ("SME_HKD", "uy_quyen_cic", "Giấy ủy quyền tra cứu CIC", "co_san"),
        ("SME_HKD", "to_khai_thue", "Tờ khai thuế 12 tháng gần nhất", "thieu"),
    ]
    conn.executemany("INSERT INTO credit_file_items VALUES (?, ?, ?, ?)", docs)

    conn.execute(
        "INSERT INTO financing_products VALUES (?, ?, ?, ?)",
        ("P-VPB-REV", "VPBank", "vay_von_luu_dong", "Vay vốn lưu động tuần hoàn"),
    )
    conn.execute(
        "INSERT INTO weekly_cashflow_forecast VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "SME_TRADING",
            "1",
            "13_tuan_dau",
            "2026-12-03",
            "2026-12-09",
            "650000000",
            "300000000",
            "400000000",
            "550000000",
        ),
    )


@pytest.fixture()
def synthetic_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a fresh temporary SQLite DB and bind H4B_DATA_DB to it."""
    db_file = tmp_path / "working_capital_test.sqlite"
    conn = sqlite3.connect(db_file)
    try:
        conn.executescript(SCHEMA_SQL)
        _seed_fixture_data(conn)
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setenv("H4B_DATA_DB", str(db_file))
    return db_file


@pytest.fixture()
def consent_store() -> ConsentStore:
    """Return an isolated ConsentStore per test."""
    return ConsentStore()


@pytest.fixture()
def client(synthetic_db_path: Path, consent_store: ConsentStore) -> TestClient:
    """Return a FastAPI TestClient wired to the synthetic fixture DB."""
    _ = synthetic_db_path
    app = create_app(consent_store=consent_store)
    return TestClient(app)
