"""Tests for PII masking and cross-customer consent isolation."""

from __future__ import annotations

from pathlib import Path

from app.security.consent import ConsentStore
from app.security.pii import (
    mask_account_number,
    mask_business_name,
    mask_tax_code,
    redact_text_for_log,
)


def test_pii_masking_helpers() -> None:
    assert mask_tax_code("SYN0000009") == "SYN****009"
    assert mask_tax_code("") == ""
    assert mask_account_number("880000901") == "880***901"
    assert mask_account_number("123456") == "******"
    assert mask_business_name("Công ty TNHH ABC", "SME0009") == "[MASKED_ENTITY:SME0009]"


def test_redact_text_for_log_scrubs_tax_and_account_ids() -> None:
    raw = "Khách hàng MST SYN0000999 chuyển từ TK 880999888"
    scrubbed = redact_text_for_log(raw)
    assert "SYN0000999" not in scrubbed
    assert "880999888" not in scrubbed
    assert "[TAX_ID_MASKED]" in scrubbed
    assert "[ACCOUNT_****9888]" in scrubbed


def test_redaction_keeps_invoice_codes_and_masks_free_text_identifiers() -> None:
    values = (
        "customer@example.com",
        "+84 912 345 678",
        "012345678912",
        "504839000001067",
    )
    raw = (
        f"Email {values[0]}, SĐT {values[1]}, CCCD {values[2]}, "
        f"tài khoản {values[3]}, hóa đơn AR-SME0009-0055 chậm 14 ngày"
    )
    scrubbed = redact_text_for_log(raw)
    assert all(value not in scrubbed for value in values)
    assert "[EMAIL_MASKED]" in scrubbed
    assert "[PHONE_MASKED]" in scrubbed
    assert "AR-SME0009-0055 chậm 14 ngày" in scrubbed


def test_consent_store_isolation_and_revocation() -> None:
    store = ConsentStore()
    rec = store.record_consent("SME_TRADING", scopes=["cic", "core_banking"])

    assert store.has_consent("SME_TRADING", "cic") is True
    assert store.has_consent("SME_TRADING", "core_banking") is True
    assert store.has_consent("SME_TRADING", "e_invoice") is False
    # Consent for SME_TRADING must never grant access for SME_HKD
    assert store.has_consent("SME_HKD", "cic") is False
    assert store.list_consents("SME_HKD") == []

    assert store.revoke_consent("SME_TRADING", rec.consent_id) is True
    assert store.has_consent("SME_TRADING", "cic") is False


def test_case_consent_persists_and_revocation_is_visible_to_other_connections(
    tmp_path: Path,
) -> None:
    path = tmp_path / "app.sqlite"
    first = ConsentStore(path)
    first.record_consent("SME_TRADING", scopes=["cic", "e_invoice"])
    first.record_consent("SME_TRADING", scopes=["core_banking"])
    first.record_consent("SME_HKD", scopes=["cic"])

    second = ConsentStore(path)
    assert second.has_consent("SME_TRADING", "e_invoice")
    assert second.revoke_all("SME_TRADING") == 2
    assert first.revoke_all("SME_TRADING") == 0
    assert all(record.revoked for record in first.list_consents("SME_TRADING"))
    assert first.has_consent("SME_HKD", "cic")
