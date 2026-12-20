"""Vercel entrypoint: resolve bundled dataset and writable /tmp app DB before app import."""

from __future__ import annotations

import os
from pathlib import Path

_BASE = Path(__file__).resolve().parent
os.environ.setdefault("H4B_DATA_DB", str(_BASE / "data" / "working_capital.sqlite"))
os.environ.setdefault("H4B_APP_DB", "/tmp/h4b_app.sqlite")
# Each serverless instance has its own /tmp DB: trust only signed consent tokens so that
# consent recorded (or revoked) on one instance is enforced the same way on every other.
os.environ.setdefault("H4B_CONSENT_MODE", "token")

from app.main import app  # noqa: E402

__all__ = ["app"]
