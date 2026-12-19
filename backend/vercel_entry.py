"""Vercel entrypoint: resolve bundled dataset and writable /tmp app DB before app import."""

from __future__ import annotations

import os
from pathlib import Path

_BASE = Path(__file__).resolve().parent
os.environ.setdefault("H4B_DATA_DB", str(_BASE / "data" / "working_capital.sqlite"))
os.environ.setdefault("H4B_APP_DB", "/tmp/h4b_app.sqlite")

from app.main import app  # noqa: E402

__all__ = ["app"]
