"""Tests for H4B_DATA_DB resolution and read-only SQLite access."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.config import DatasetConfigError, load_settings, resolve_data_db_path
from app.db import (
    get_dataset_health,
    get_readonly_connection,
    parse_bool_flag,
    parse_float,
    parse_int,
)


def test_resolve_data_db_missing_env_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("H4B_DATA_DB", raising=False)
    with pytest.raises(DatasetConfigError, match="H4B_DATA_DB"):
        resolve_data_db_path()


def test_resolve_data_db_nonexistent_path_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "does_not_exist.sqlite"
    monkeypatch.setenv("H4B_DATA_DB", str(missing))
    with pytest.raises(DatasetConfigError, match="Không tìm thấy"):
        load_settings()


def test_readonly_connection_blocks_writes(synthetic_db_path: Path) -> None:
    with get_readonly_connection(synthetic_db_path) as conn:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM working_capital_cases WHERE sme_id = 'SME_TRADING'")


def test_dataset_health_reports_counts(synthetic_db_path: Path) -> None:
    health = get_dataset_health(synthetic_db_path)
    assert health["db_filename"] == synthetic_db_path.name
    assert health["missing_tables"] == []
    assert health["table_counts"]["working_capital_cases"] == 3
    assert health["table_counts"]["bank_accounts"] == 4


def test_safe_parsers_handle_empty_and_numeric_strings() -> None:
    assert parse_int("") == 0
    assert parse_int(None, default=5) == 5
    assert parse_int("679344000") == 679344000
    assert parse_float("") == 0.0
    assert parse_float("0.1202") == pytest.approx(0.1202)
    assert parse_bool_flag("1") is True
    assert parse_bool_flag("0") is False
    assert parse_bool_flag("") is False
