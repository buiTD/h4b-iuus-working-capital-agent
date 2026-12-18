"""PII masking and log/prompt redaction utilities."""

from __future__ import annotations

import re

_TAX_ID_PATTERN = re.compile(r"\bSYN\d{4,}\b", re.IGNORECASE)
_EMAIL_PATTERN = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)
_PHONE_PATTERN = re.compile(r"(?<![\w-])(?:\+84|0084|84|0)(?:[ .()-]?\d){9,10}(?![\w-])")
_LABELED_NUMBER = re.compile(
    r"\b(?P<label>mã số thuế|mst|cccd|cmnd|số tài khoản|stk|tk)"
    r"(?P<separator>\s*[:#]?\s*)(?P<digits>\d(?:[ .-]?\d){5,19})(?![\w-])",
    re.IGNORECASE,
)
_UNLABELED_IDENTIFIER = re.compile(r"(?<![\w-])\d{9,20}(?![\w-])")
_LABELED_NAME = re.compile(
    r"(\btên (?:khách hàng|người đại diện|doanh nghiệp|công ty|đối tác)\s*:\s*)[^,\n;.!?]+",
    re.IGNORECASE,
)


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
    """Remove free-text identifiers while preserving technical invoice IDs and dates."""
    if not text:
        return ""
    redacted = _EMAIL_PATTERN.sub("[EMAIL_MASKED]", text)
    redacted = _TAX_ID_PATTERN.sub("[TAX_ID_MASKED]", redacted)
    redacted = _LABELED_NUMBER.sub(_mask_labeled_number, redacted)
    redacted = _PHONE_PATTERN.sub("[PHONE_MASKED]", redacted)
    redacted = _UNLABELED_IDENTIFIER.sub("[ID_MASKED]", redacted)
    return _LABELED_NAME.sub(r"\1[COUNTERPARTY_MASKED]", redacted)


def _mask_labeled_number(match: re.Match[str]) -> str:
    label = match["label"].lower()
    if label in {"mst", "mã số thuế"}:
        token = "[TAX_ID_MASKED]"
    elif label in {"cccd", "cmnd"}:
        token = "[ID_MASKED]"
    else:
        last_four = re.sub(r"\D", "", match["digits"])[-4:]
        token = f"[ACCOUNT_****{last_four}]"
    return match["label"] + match["separator"] + token
