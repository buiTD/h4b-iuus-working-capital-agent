"""Connections for mutable application state, separate from the BTC dataset."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Any


def shared_database(location: str | None = None) -> bool:
    return bool(
        (location or os.getenv("H4B_APP_DATABASE_URL", "").strip()).startswith(
            ("postgresql://", "postgres://")
        )
    )


def application_database_location() -> str:
    url = os.getenv("H4B_APP_DATABASE_URL", "").strip()
    if url and not shared_database(url):
        raise RuntimeError("H4B_APP_DATABASE_URL must be a PostgreSQL DSN")
    if url:
        return url
    location = os.getenv("H4B_APP_DB", "h4b_app.sqlite")
    dataset = os.getenv("H4B_DATA_DB")
    if dataset and Path(location).resolve() == Path(dataset).resolve():
        raise RuntimeError("H4B_APP_DB must be separate from the read-only BTC dataset")
    return location


class PostgresConnection:
    """Use the existing parameterized repository queries on PostgreSQL."""

    def __init__(self, location: str, *, named_rows: bool = False) -> None:
        import psycopg
        from psycopg.rows import dict_row, tuple_row

        self._conn = psycopg.connect(
            location,
            row_factory=dict_row if named_rows else tuple_row,
            connect_timeout=4,
            prepare_threshold=None,
        )

    def execute(self, statement: str, params: tuple = ()) -> Any:
        return self._conn.execute(statement.replace("?", "%s"), params)

    def executescript(self, script: str) -> None:
        # Serialize initial schema creation across serverless cold starts.
        self.execute("SELECT pg_advisory_xact_lock(981304128)")
        for statement in script.split(";"):
            if statement.strip():
                self.execute(
                    statement.replace(
                        "INTEGER PRIMARY KEY AUTOINCREMENT",
                        "BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY",
                    )
                )

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> PostgresConnection:
        return self

    def __exit__(self, exc_type: Any, _error: Any, _traceback: Any) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def connect(location: str, *, named_rows: bool = False, timeout: float = 5) -> Any:
    if shared_database(location):
        return PostgresConnection(location, named_rows=named_rows)
    conn = sqlite3.connect(location, check_same_thread=False, timeout=timeout)
    if named_rows:
        conn.row_factory = sqlite3.Row
    return conn


class RuntimeStore:
    def __init__(self, location: str | Path, schema: str, *, named_rows: bool = False) -> None:
        self.location = str(location)
        self.named_rows = named_rows
        self._lock = Lock()
        if not shared_database(self.location) and self.location != ":memory:":
            Path(self.location).parent.mkdir(parents=True, exist_ok=True)
        self._memory = (
            connect(self.location, named_rows=named_rows) if self.location == ":memory:" else None
        )
        with self.transaction() as conn:
            conn.executescript(schema)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        conn = self._memory
        if conn is not None:
            with self._lock, conn:
                yield conn
            return
        conn = connect(self.location, named_rows=self.named_rows)
        try:
            with conn:
                yield conn
        finally:
            conn.close()
