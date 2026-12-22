"""Vietnamese number formatting for text the engine shows to RMs and SMEs.

Vietnamese uses "." as the thousands separator and "," as the decimal separator
(1.651.126.540 VND; -9,90%). Every narrative string goes through these helpers so the
backend matches the frontend's ``toLocaleString("vi-VN")`` output.
"""

from __future__ import annotations

from decimal import Decimal


def fmt_int(value: int | float | Decimal) -> str:
    """Integer with "." thousands separators: 1651126540 -> "1.651.126.540"."""
    return format(int(round(value)), ",").replace(",", ".")


def fmt_dec(value: int | float | Decimal, digits: int = 2) -> str:
    """Decimal with "," as decimal mark: -9.9 -> "-9,90"."""
    raw = format(float(value), f",.{digits}f")
    return raw.replace(",", "\0").replace(".", ",").replace("\0", ".")


def fmt_pct(ratio: int | float | Decimal, digits: int = 0) -> str:
    """Ratio as a percentage: 0.02 -> "2%", 0.1036 with digits=2 -> "10,36%"."""
    return f"{fmt_dec(float(ratio) * 100, digits)}%"


def fmt_vnd_short(value: int | float | Decimal) -> str:
    """Show amounts in conversational Vietnamese; exact amounts stay in the data."""
    if abs(value) >= 1_000_000_000:
        return f"{fmt_dec(value / 1_000_000_000, 3).rstrip('0').rstrip(',')} tỷ đồng"
    if abs(value) >= 1_000_000:
        return f"{fmt_dec(value / 1_000_000, 1).rstrip('0').rstrip(',')} triệu đồng"
    return f"{fmt_int(value)} đồng"
