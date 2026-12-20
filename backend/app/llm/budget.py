"""Count outbound attempts in the local application database."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing


def reserve_attempt(db_path: str, *, per_minute: int, per_day: int) -> bool:
    """Reserve one DeepSeek attempt across workers using the same SQLite file."""
    if db_path == ":memory:" or not per_minute or not per_day:
        return False
    now = time.time()
    with closing(sqlite3.connect(db_path, timeout=0.2)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS deepseek_attempts (reserved_at REAL NOT NULL)")
        conn.execute("DELETE FROM deepseek_attempts WHERE reserved_at <= ?", (now - 86400,))
        daily, minute = conn.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN reserved_at > ? THEN 1 END) FROM deepseek_attempts",
            (now - 60,),
        ).fetchone()
        if minute >= per_minute or daily >= per_day:
            return False
        conn.execute("INSERT INTO deepseek_attempts VALUES (?)", (now,))
        return True
