"""Tests for PII masking and cross-customer consent isolation."""

from __future__ import annotations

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
    assert "SYN****999" in scrubbed
    assert "880***888" in scrubbed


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
