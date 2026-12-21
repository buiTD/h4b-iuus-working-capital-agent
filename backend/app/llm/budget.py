"""Count outbound attempts in the application database."""

from __future__ import annotations

import time
from contextlib import closing

from app.runtime_db import connect, shared_database


def reserve_attempt(db_path: str, *, per_minute: int, per_day: int) -> bool:
    """Reserve one DeepSeek attempt across workers using the same database."""
    if db_path == ":memory:" or not per_minute or not per_day:
        return False
    with closing(connect(db_path, timeout=0.2)) as conn, conn:
        if shared_database(db_path):
            conn.execute("SET LOCAL lock_timeout = '400ms'")
            conn.execute("SELECT pg_advisory_xact_lock(981304129)")
        else:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS deepseek_attempts (reserved_at DOUBLE PRECISION NOT NULL)"
        )
        now = time.time()
        conn.execute("DELETE FROM deepseek_attempts WHERE reserved_at <= ?", (now - 86400,))
        daily, minute = conn.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN reserved_at > ? THEN 1 END) FROM deepseek_attempts",
            (now - 60,),
        ).fetchone()
        if minute >= per_minute or daily >= per_day:
            return False
        conn.execute("INSERT INTO deepseek_attempts VALUES (?)", (now,))
        return True
