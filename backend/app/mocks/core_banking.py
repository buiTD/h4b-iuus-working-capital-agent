"""Simulated Core Banking service with strict VND/USD separation & reconciliation."""

from __future__ import annotations

from pathlib import Path

from app.config import AS_OF_DATE, ILLUSTRATIVE_USD_VND_RATE
from app.db import get_readonly_connection, parse_float, parse_int
from app.mocks.models import (
    CashflowReconciliation,
    CoreBankingResponse,
    ExistingCreditLimitSummary,
    Provenance,
    RecentTransactionItem,
    TransactionSummary,
    USDAccountSummary,
    VNDAccountSummary,
)
from app.security.consent import ConsentRequiredError, ConsentStore, SMENotFoundError
from app.security.pii import mask_account_number, redact_text_for_log


class MockCoreBankingService:
    """Provides simulated bank balances, statement reconciliation, and txn summary."""

    def __init__(self, db_path: Path, consent_store: ConsentStore) -> None:
        self._db_path = Path(db_path)
        self._consent_store = consent_store

    def get_snapshot(self, sme_id: str, recent_limit: int = 20) -> CoreBankingResponse:
        """Fetch Core Banking snapshot for sme_id after verifying 'core_banking' consent."""
        normalized_sme = sme_id.strip()
        consent = self._consent_store.get_active_consent(normalized_sme, "core_banking")
        if consent is None:
            raise ConsentRequiredError(normalized_sme, "core_banking")

        with get_readonly_connection(self._db_path) as conn:
            case_row = conn.execute(
                """
                SELECT
                    case_id,
                    ngan_hang_chinh,
                    du_no_hien_huu_vnd,
                    han_muc_tong_vnd,
                    han_muc_chua_dung_vnd,
                    lai_suat_han_muc_hien_huu
                FROM working_capital_cases
                WHERE sme_id = ?
                """,
                (normalized_sme,),
            ).fetchone()

            if case_row is None:
                raise SMENotFoundError(normalized_sme)

            account_rows = conn.execute(
                """
                SELECT
                    account_id,
                    ngan_hang,
                    so_tai_khoan_gia_lap,
                    loai_tai_khoan,
                    loai_tien,
                    ngay_dau_ky,
                    so_du_dau_ky_vnd,
                    so_du_so_sach_vnd,
                    so_du_kha_dung_vnd,
                    giao_dich_cho_xu_ly_vnd,
                    ngay_sao_ke,
                    ty_gia_quy_doi_minh_hoa,
                    ghi_chu
                FROM bank_accounts
                WHERE sme_id = ?
                ORDER BY CASE WHEN loai_tien = 'VND' THEN 0 ELSE 1 END, account_id ASC
                """,
                (normalized_sme,),
            ).fetchall()

            txn_agg_rows = conn.execute(
                """
                SELECT
                    account_id,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ? AND huong = 'ghi_co'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS total_credit_vnd,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ? AND huong = 'ghi_no'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS total_debit_vnd
                FROM bank_transactions
                WHERE sme_id = ?
                GROUP BY account_id
                """,
                (AS_OF_DATE, AS_OF_DATE, normalized_sme),
            ).fetchall()

            summary_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_transactions,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ?
                                 AND huong = 'ghi_co' AND loai != 'rut_von_chu'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS operating_inflow_vnd,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ?
                                 AND huong = 'ghi_no' AND loai != 'rut_von_chu'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS operating_outflow_vnd,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ? AND loai = 'rut_von_chu'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS rut_von_chu_vnd,
                    SUM(
                        CASE
                            WHEN trang_thai = 'thanh_cong' AND ngay < ? AND loai = 'chi_lai_vay'
                            THEN CAST(so_tien_vnd AS INTEGER)
                            ELSE 0
                        END
                    ) AS chi_lai_vay_vnd
                FROM bank_transactions
                WHERE sme_id = ?
                """,
                (AS_OF_DATE, AS_OF_DATE, AS_OF_DATE, AS_OF_DATE, normalized_sme),
            ).fetchone()

            recent_rows = (
                conn.execute(
                    """
                    SELECT
                        txn_id,
                        account_id,
                        ngay,
                        huong,
                        so_tien_vnd,
                        loai,
                        doi_tac,
                        noi_dung,
                        kenh
                    FROM bank_transactions
                    WHERE sme_id = ?
                    ORDER BY ngay DESC, txn_id DESC
                    LIMIT ?
                    """,
                    (normalized_sme, max(0, recent_limit)),
                ).fetchall()
                if recent_limit > 0
                else []
            )

        agg_by_account = {
            str(r["account_id"]): (
                parse_int(r["total_credit_vnd"]),
                parse_int(r["total_debit_vnd"]),
            )
            for r in txn_agg_rows
        }

        vnd_accounts: list[VNDAccountSummary] = []
        usd_accounts: list[USDAccountSummary] = []
        reconciliations: list[CashflowReconciliation] = []
        account_ids: list[str] = []

        for acc in account_rows:
            acc_id = str(acc["account_id"])
            account_ids.append(acc_id)
            currency = str(acc["loai_tien"] or "VND").strip().upper()
            masked_no = mask_account_number(acc["so_tai_khoan_gia_lap"])

            if currency == "USD":
                fx_rate = parse_int(
                    acc["ty_gia_quy_doi_minh_hoa"],
                    default=ILLUSTRATIVE_USD_VND_RATE,
                )
                note = (
                    str(acc["ghi_chu"] or "").strip()
                    or "Số dư USD không được tự động cộng vào dự báo VND."
                )
                usd_accounts.append(
                    USDAccountSummary(
                        account_id=acc_id,
                        ngan_hang=str(acc["ngan_hang"] or ""),
                        so_tai_khoan_masked=masked_no,
                        loai_tai_khoan=str(acc["loai_tai_khoan"] or ""),
                        balance_usd=parse_int(acc["so_du_so_sach_vnd"]),
                        available_usd=parse_int(acc["so_du_kha_dung_vnd"]),
                        illustrative_fx_rate=fx_rate,
                        excluded_from_vnd_forecast=True,
                        ngay_sao_ke=str(acc["ngay_sao_ke"] or AS_OF_DATE),
                        note=note,
                    )
                )
                continue

            opening = parse_int(acc["so_du_dau_ky_vnd"])
            closing_book = parse_int(acc["so_du_so_sach_vnd"])
            available_vnd = parse_int(acc["so_du_kha_dung_vnd"])
            vnd_accounts.append(
                VNDAccountSummary(
                    account_id=acc_id,
                    ngan_hang=str(acc["ngan_hang"] or ""),
                    so_tai_khoan_masked=masked_no,
                    loai_tai_khoan=str(acc["loai_tai_khoan"] or ""),
                    ngay_dau_ky=str(acc["ngay_dau_ky"] or ""),
                    so_du_dau_ky_vnd=opening,
                    so_du_so_sach_vnd=closing_book,
                    so_du_kha_dung_vnd=available_vnd,
                    giao_dich_cho_xu_ly_vnd=parse_int(acc["giao_dich_cho_xu_ly_vnd"]),
                    ngay_sao_ke=str(acc["ngay_sao_ke"] or AS_OF_DATE),
                )
            )
            credit_sum, debit_sum = agg_by_account.get(acc_id, (0, 0))
            expected_closing = opening + credit_sum - debit_sum
            diff = closing_book - expected_closing
            reconciliations.append(
                CashflowReconciliation(
                    account_id=acc_id,
                    so_du_dau_ky_vnd=opening,
                    total_credit_vnd=credit_sum,
                    total_debit_vnd=debit_sum,
                    expected_closing_vnd=expected_closing,
                    so_du_so_sach_vnd=closing_book,
                    difference_vnd=diff,
                    is_reconciled=(diff == 0),
                )
            )

        total_available_vnd = sum(acc.so_du_kha_dung_vnd for acc in vnd_accounts)
        all_reconciled = bool(reconciliations) and all(r.is_reconciled for r in reconciliations)

        recent_txns = [
            RecentTransactionItem(
                txn_id=str(tx["txn_id"]),
                account_id=str(tx["account_id"]),
                ngay=str(tx["ngay"]),
                huong=str(tx["huong"]),
                so_tien_vnd=parse_int(tx["so_tien_vnd"]),
                loai=str(tx["loai"]),
                doi_tac=redact_text_for_log(str(tx["doi_tac"] or "")),
                noi_dung=redact_text_for_log(str(tx["noi_dung"] or "")),
                kenh=str(tx["kenh"] or ""),
            )
            for tx in recent_rows
        ]

        txn_summary = TransactionSummary(
            total_transactions=parse_int(summary_row["total_transactions"]) if summary_row else 0,
            operating_inflow_vnd=(
                parse_int(summary_row["operating_inflow_vnd"]) if summary_row else 0
            ),
            operating_outflow_vnd=(
                parse_int(summary_row["operating_outflow_vnd"]) if summary_row else 0
            ),
            rut_von_chu_vnd=parse_int(summary_row["rut_von_chu_vnd"]) if summary_row else 0,
            chi_lai_vay_vnd=parse_int(summary_row["chi_lai_vay_vnd"]) if summary_row else 0,
            recent_transactions=recent_txns,
        )

        credit_limit = ExistingCreditLimitSummary(
            ngan_hang_chinh=str(case_row["ngan_hang_chinh"] or ""),
            du_no_hien_huu_vnd=parse_int(case_row["du_no_hien_huu_vnd"]),
            han_muc_tong_vnd=parse_int(case_row["han_muc_tong_vnd"]),
            han_muc_chua_dung_vnd=parse_int(case_row["han_muc_chua_dung_vnd"]),
            lai_suat_han_muc_hien_huu=parse_float(case_row["lai_suat_han_muc_hien_huu"]),
        )

        return CoreBankingResponse(
            consent_id=consent.consent_id,
            sme_id=normalized_sme,
            total_available_vnd=total_available_vnd,
            vnd_accounts=vnd_accounts,
            usd_accounts=usd_accounts,
            reconciliation=reconciliations,
            all_vnd_reconciled=all_reconciled,
            transaction_summary=txn_summary,
            existing_credit_limit=credit_limit,
            provenance=Provenance(
                source_system="mock_core_banking",
                source_tables=["working_capital_cases", "bank_accounts", "bank_transactions"],
                record_ids=[str(case_row["case_id"]), *account_ids],
                query_sme_id=normalized_sme,
            ),
        )
