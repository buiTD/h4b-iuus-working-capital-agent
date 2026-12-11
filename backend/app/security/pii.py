"""PII masking and log/prompt redaction utilities."""

from __future__ import annotations

import re

_TAX_ID_PATTERN = re.compile(r"\bSYN\d{4,}\b", re.IGNORECASE)
_BANK_ACC_PATTERN = re.compile(r"\b880\d{4,}\b")


def mask_tax_code(tax_code: str | None) -> str:
    """Mask synthetic or real tax IDs, keeping prefix and last 3 digits."""
    value = (tax_code or "").strip()
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    if value.upper().startswith("SYN") and len(value) > 6:
        return f"{value[:3]}{'*' * (len(value) - 6)}{value[-3:]}"
    return f"{'*' * (len(value) - 3)}{value[-3:]}"


def mask_account_number(account_no: str | None) -> str:
    """Mask bank account numbers, keeping first 3 and last 3 digits."""
    value = (account_no or "").strip()
    if not value:
        return ""
    if len(value) <= 6:
        return "*" * len(value)
    return f"{value[:3]}{'*' * (len(value) - 6)}{value[-3:]}"


def mask_business_name(name: str | None, sme_id: str) -> str:
    """Replace legal business names with a non-PII entity token for LLM prompts/logs."""
    _ = name
    return f"[MASKED_ENTITY:{sme_id}]"


def redact_text_for_log(text: str | None) -> str:
    """Scrub tax IDs (SYN...) and bank accounts (880...) from logs or prompt text."""
    if not text:
        return ""
    redacted = _TAX_ID_PATTERN.sub(lambda m: mask_tax_code(m.group(0)), text)
    redacted = _BANK_ACC_PATTERN.sub(lambda m: mask_account_number(m.group(0)), redacted)
    return redacted
