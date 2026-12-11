"""Read-only SQLite access helpers and safe parsing for TEXT dataset columns."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REQUIRED_TABLES = (
    "working_capital_cases",
    "bank_accounts",
    "bank_transactions",
    "accounts_receivable",
    "accounts_payable",
    "credit_file_items",
    "financing_products",
    "weekly_cashflow_forecast",
)


@contextmanager
def get_readonly_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open the SQLite dataset strictly in read-only URI mode."""
    resolved = Path(db_path).resolve()
    uri = f"{resolved.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def parse_int(value: Any, default: int = 0) -> int:
    """Parse TEXT/numeric SQLite fields safely into int."""
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    text = str(value).strip()
    if text == "":
        return default
    try:
        return int(text)
    except ValueError:
        try:
            return int(round(float(text)))
        except ValueError:
            return default


def parse_float(value: Any, default: float = 0.0) -> float:
    """Parse TEXT/numeric SQLite fields safely into float."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text == "":
        return default
    try:
        return float(text)
    except ValueError:
        return default


def parse_bool_flag(value: Any) -> bool:
    """Parse '1'/'0'/boolean flags safely into bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    text = str(value or "").strip().lower()
    return text in {"1", "true", "yes"}


def get_dataset_health(db_path: Path) -> dict[str, Any]:
    """Verify required tables exist and return aggregate row counts (no PII)."""
    with get_readonly_connection(db_path) as conn:
        existing_tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        missing = [table for table in REQUIRED_TABLES if table not in existing_tables]
        table_counts: dict[str, int] = {}
        for table in REQUIRED_TABLES:
            if table in existing_tables:
                # Table name comes from the static REQUIRED_TABLES tuple above.
                cnt = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                table_counts[table] = int(cnt)

    return {
        "db_filename": Path(db_path).name,
        "missing_tables": missing,
        "table_counts": table_counts,
    }
