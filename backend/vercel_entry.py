"""Vercel entrypoint: resolve bundled dataset and writable /tmp app DB before app import."""

from __future__ import annotations

import os
from pathlib import Path

_BASE = Path(__file__).resolve().parent
os.environ.setdefault("H4B_DATA_DB", str(_BASE / "data" / "working_capital.sqlite"))
os.environ.setdefault("H4B_APP_DB", "/tmp/h4b_app.sqlite")
# Without a shared DSN, the public sandbox retains the signed-state fallback.
# Configured PostgreSQL takes precedence over the temporary per-instance store.
os.environ.setdefault("H4B_CONSENT_MODE", "token")

from app.main import app  # noqa: E402

__all__ = ["app"]
