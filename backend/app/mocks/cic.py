"""Simulated CIC (Credit Information Center) service."""

from __future__ import annotations

from pathlib import Path

from app.db import get_readonly_connection, parse_bool_flag, parse_float, parse_int
from app.mocks.models import CICReportResponse, Provenance
from app.security.consent import ConsentRequiredError, ConsentStore, SMENotFoundError
from app.security.pii import mask_tax_code


class MockCICService:
    """Provides simulated CIC debt-group, overdue, collateral, and limit info."""

    def __init__(self, db_path: Path, consent_store: ConsentStore) -> None:
        self._db_path = Path(db_path)
        self._consent_store = consent_store

    def get_report(self, sme_id: str) -> CICReportResponse:
        """Fetch CIC snapshot for sme_id after verifying active 'cic' consent."""
        normalized_sme = sme_id.strip()
        consent = self._consent_store.get_active_consent(normalized_sme, "cic")
        if consent is None:
            raise ConsentRequiredError(normalized_sme, "cic")

        with get_readonly_connection(self._db_path) as conn:
            case_row = conn.execute(
                """
                SELECT
                    case_id,
                    sme_id,
                    ma_so_thue_gia_lap,
                    loai_hinh,
                    nhom_no_cic,
                    no_qua_han,
                    ngan_hang_chinh,
                    du_no_hien_huu_vnd,
                    han_muc_tong_vnd,
                    han_muc_chua_dung_vnd,
                    lai_suat_han_muc_hien_huu,
                    loai_tsbd,
                    gia_tri_tsbd_vnd
                FROM working_capital_cases
                WHERE sme_id = ?
                """,
                (normalized_sme,),
            ).fetchone()

            if case_row is None:
                raise SMENotFoundError(normalized_sme)

            auth_doc_row = conn.execute(
                """
                SELECT trang_thai
                FROM credit_file_items
                WHERE sme_id = ? AND ma_ho_so = 'uy_quyen_cic'
                LIMIT 1
                """,
                (normalized_sme,),
            ).fetchone()

        nhom_no_cic = parse_int(case_row["nhom_no_cic"], default=1)
        no_qua_han = parse_bool_flag(case_row["no_qua_han"])
        du_no = parse_int(case_row["du_no_hien_huu_vnd"])
        han_muc_tong = parse_int(case_row["han_muc_tong_vnd"])
        han_muc_chua_dung = parse_int(case_row["han_muc_chua_dung_vnd"])
        lai_suat = parse_float(case_row["lai_suat_han_muc_hien_huu"])
        loai_tsbd = str(case_row["loai_tsbd"] or "khong").strip() or "khong"
        gia_tri_tsbd = parse_int(case_row["gia_tri_tsbd_vnd"])
        auth_status = str(auth_doc_row["trang_thai"]) if auth_doc_row is not None else "unknown"

        risk_flags: list[str] = []
        if nhom_no_cic >= 2:
            risk_flags.append("CIC_GROUP_2_OR_HIGHER")
        if no_qua_han:
            risk_flags.append("OVERDUE_DEBT_ACTIVE")
        if auth_status == "thieu":
            risk_flags.append("MISSING_CIC_AUTH_DOC")
        if loai_tsbd == "khong" or gia_tri_tsbd <= 0:
            risk_flags.append("NO_COLLATERAL_RECORDED")
        if han_muc_tong > 0 and (du_no / han_muc_tong) >= 0.90:
            risk_flags.append("EXISTING_LIMIT_NEAR_EXHAUSTION")

        return CICReportResponse(
            consent_id=consent.consent_id,
            sme_id=normalized_sme,
            ma_so_thue_masked=mask_tax_code(case_row["ma_so_thue_gia_lap"]),
            loai_hinh=str(case_row["loai_hinh"] or ""),
            nhom_no_cic=nhom_no_cic,
            no_qua_han=no_qua_han,
            ngan_hang_chinh=str(case_row["ngan_hang_chinh"] or ""),
            du_no_hien_huu_vnd=du_no,
            han_muc_tong_vnd=han_muc_tong,
            han_muc_chua_dung_vnd=han_muc_chua_dung,
            lai_suat_han_muc_hien_huu=lai_suat,
            loai_tsbd=loai_tsbd,
            gia_tri_tsbd_vnd=gia_tri_tsbd,
            cic_authorization_doc_status=auth_status,
            risk_flags=risk_flags,
            provenance=Provenance(
                source_system="mock_cic",
                source_tables=["working_capital_cases", "credit_file_items"],
                record_ids=[str(case_row["case_id"]), f"{normalized_sme}:uy_quyen_cic"],
                query_sme_id=normalized_sme,
            ),
        )
