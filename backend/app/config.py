"""Application configuration and H4B_DATA_DB resolution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

AS_OF_DATE = "2026-12-03"
ILLUSTRATIVE_USD_VND_RATE = 25400
NON_APPROVAL_DISCLAIMER = (
    "Dữ liệu mô phỏng phục vụ phân tích và tư vấn vốn lưu động; "
    "không phải kết quả thẩm định hay cam kết phê duyệt tín dụng."
)


class DatasetConfigError(RuntimeError):
    """Raised when H4B_DATA_DB is missing or points to an unreadable path."""


@dataclass(frozen=True)
class Settings:
    """Runtime configuration loaded from environment variables."""

    data_db_path: Path
    app_env: str = "development"
    log_level: str = "INFO"
    strict_consent: bool = True


def _parse_env_bool(value: str | None, default: bool = True) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def resolve_data_db_path(explicit_path: Path | str | None = None) -> Path:
    """Resolve and validate the SQLite dataset path from explicit arg or H4B_DATA_DB."""
    raw = str(explicit_path).strip() if explicit_path is not None else ""
    if not raw:
        raw = os.environ.get("H4B_DATA_DB", "").strip()

    if not raw:
        raise DatasetConfigError(
            "Biến môi trường H4B_DATA_DB chưa được cấu hình. "
            "Vui lòng thiết lập H4B_DATA_DB trong file .env hoặc environment trỏ tới "
            "working_capital.sqlite."
        )

    candidate = Path(raw).expanduser().resolve()
    if not candidate.exists() or not candidate.is_file():
        raise DatasetConfigError(
            f"Không tìm thấy file dataset tại H4B_DATA_DB='{candidate}'. "
            "Vui lòng kiểm tra lại đường dẫn tới working_capital.sqlite."
        )
    return candidate


def load_settings(explicit_db_path: Path | str | None = None) -> Settings:
    """Load settings from .env (without overriding existing env vars) and validate DB."""
    load_dotenv(override=False)
    db_path = resolve_data_db_path(explicit_db_path)
    return Settings(
        data_db_path=db_path,
        app_env=os.environ.get("H4B_APP_ENV", "development").strip() or "development",
        log_level=os.environ.get("H4B_LOG_LEVEL", "INFO").strip().upper() or "INFO",
        strict_consent=_parse_env_bool(os.environ.get("H4B_STRICT_CONSENT"), default=True),
    )
