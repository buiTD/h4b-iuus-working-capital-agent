"""Unit tests for Mock CIC, Mock Core Banking, and Mock e-Invoice services."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.mocks.cic import MockCICService
from app.mocks.core_banking import MockCoreBankingService
from app.mocks.einvoice import MockEInvoiceService
from app.security.consent import ConsentRequiredError, ConsentStore, SMENotFoundError


def test_mock_cic_enforces_consent_and_masks_tax_code(
    synthetic_db_path: Path, consent_store: ConsentStore
) -> None:
    svc = MockCICService(synthetic_db_path, consent_store)
    with pytest.raises(ConsentRequiredError):
        svc.get_report("SME_USD_OVERDUE")

    consent_store.record_consent("SME_USD_OVERDUE", scopes=["cic"])
    report = svc.get_report("SME_USD_OVERDUE")

    assert report.is_mock is True
    assert report.sme_id == "SME_USD_OVERDUE"
    assert report.ma_so_thue_masked == "SYN****202"
    assert "SYN0000202" not in report.model_dump_json()
    assert report.nhom_no_cic == 4
    assert report.no_qua_han is True
    assert report.cic_authorization_doc_status == "thieu"
    assert {
        "CIC_GROUP_2_OR_HIGHER",
        "OVERDUE_DEBT_ACTIVE",
        "MISSING_CIC_AUTH_DOC",
        "NO_COLLATERAL_RECORDED",
        "EXISTING_LIMIT_NEAR_EXHAUSTION",
    }.issubset(set(report.risk_flags))


def test_mock_core_banking_separates_usd_and_reconciles_vnd(
    synthetic_db_path: Path, consent_store: ConsentStore
) -> None:
    svc = MockCoreBankingService(synthetic_db_path, consent_store)
    consent_store.record_consent("SME_USD_OVERDUE", scopes=["core_banking"])
    snap = svc.get_snapshot("SME_USD_OVERDUE")

    # Total available VND must exclude the 8,000 USD account
    assert snap.total_available_vnd == 220_000_000
    assert len(snap.vnd_accounts) == 1
    assert len(snap.usd_accounts) == 1
    assert snap.usd_accounts[0].balance_usd == 8000
    assert snap.usd_accounts[0].excluded_from_vnd_forecast is True
    assert snap.usd_accounts[0].so_tai_khoan_masked == "880***202"

    # Statement reconciliation: 300M + 200M - 180M - 100M = 220M
    assert snap.all_vnd_reconciled is True
    assert snap.reconciliation[0].difference_vnd == 0

    # rut_von_chu must be separated from operating outflows
    assert snap.transaction_summary.operating_inflow_vnd == 200_000_000
    assert snap.transaction_summary.operating_outflow_vnd == 180_000_000
    assert snap.transaction_summary.rut_von_chu_vnd == 100_000_000


def test_mock_core_banking_redacts_transaction_text(
    synthetic_db_path: Path, consent_store: ConsentStore
) -> None:
    svc = MockCoreBankingService(synthetic_db_path, consent_store)
    consent_store.record_consent("SME_TRADING", scopes=["core_banking"])
    snap = svc.get_snapshot("SME_TRADING")

    dumped = snap.model_dump_json()
    assert "SYN0000999" not in dumped
    assert "880999888" not in dumped
    assert "[TAX_ID_MASKED]" in dumped
    assert "[ACCOUNT_****9888]" in dumped or "[ID_MASKED]" in dumped
    assert snap.transaction_summary.chi_lai_vay_vnd == 50_000_000


def test_mock_einvoice_categorizes_b2b_marketplace_export_and_ap(
    synthetic_db_path: Path, consent_store: ConsentStore
) -> None:
    svc = MockEInvoiceService(synthetic_db_path, consent_store)

    consent_store.record_consent("SME_TRADING", scopes=["e_invoice"])
    trading = svc.get_summary("SME_TRADING")
    assert trading.co_hoa_don_dien_tu is True
    assert trading.open_ar_count == 2  # AR-T-3 is da_thu (0 remaining)
    assert trading.total_open_ar_vnd == 1_100_000_000
    assert trading.confirmed_b2b_ar_vnd == 900_000_000
    assert trading.overdue_ar_count == 1
    assert trading.overdue_ar_vnd == 200_000_000
    assert trading.open_ap_count == 2
    assert trading.total_open_ap_vnd == 750_000_000
    assert trading.upcoming_payables[0].bill_id == "AP-T-2"  # soonest due date first

    consent_store.record_consent("SME_USD_OVERDUE", scopes=["e_invoice"])
    ecom = svc.get_summary("SME_USD_OVERDUE")
    # san_tmdt AR is confirmed=1 in fixture, yet MUST NOT be counted as confirmed B2B factoring AR
    assert ecom.marketplace_pending_ar_vnd == 420_000_000
    assert ecom.confirmed_b2b_ar_vnd == 0
    assert ecom.export_doc_ar_vnd == 300_000_000


def test_unknown_sme_raises_not_found(synthetic_db_path: Path, consent_store: ConsentStore) -> None:
    consent_store.record_consent("SME_UNKNOWN")
    with pytest.raises(SMENotFoundError):
        MockCICService(synthetic_db_path, consent_store).get_report("SME_UNKNOWN")
    with pytest.raises(SMENotFoundError):
        MockCoreBankingService(synthetic_db_path, consent_store).get_snapshot("SME_UNKNOWN")
    with pytest.raises(SMENotFoundError):
        MockEInvoiceService(synthetic_db_path, consent_store).get_summary("SME_UNKNOWN")
