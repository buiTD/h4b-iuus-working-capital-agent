"""Shared lookup for the real competition dataset used by the real-data test modules.

Order: ``H4B_REAL_DATA_DB`` → sibling checkout ``../ai-working-capital-financing`` →
the copy bundled in this repo (``backend/data/working_capital.sqlite``). The bundled
copy is tracked in git, so these tests also run in GitHub CI instead of being skipped.

Practice CSVs (``practice_t1_*.csv``) are BTC material and are not committed; point
``H4B_PRACTICE_DIR`` at the folder that contains them to run the 50/684 checks.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SIBLING_ROOT = REPO_ROOT.parent / "ai-working-capital-financing"
BUNDLED_DB = REPO_ROOT / "backend" / "data" / "working_capital.sqlite"


def locate_real_db() -> Path | None:
    env_db = os.environ.get("H4B_REAL_DATA_DB", "").strip()
    if env_db:
        candidate = Path(env_db).expanduser().resolve()
        return candidate if candidate.exists() else None
    for candidate in (SIBLING_ROOT / "data" / "working_capital.sqlite", BUNDLED_DB):
        if candidate.exists():
            return candidate
    return None


def locate_practice_csv(name: str, db_path: Path | None) -> Path | None:
    candidates: list[Path] = []
    env_dir = os.environ.get("H4B_PRACTICE_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser().resolve() / name)
    if db_path is not None:
        candidates.append(db_path.parent.parent / "practice_set" / name)
    candidates.append(SIBLING_ROOT / "practice_set" / name)
    candidates.append(REPO_ROOT / "practice_set" / name)
    return next((p for p in candidates if p.exists()), None)


SKIP_DB_REASON = "Không tìm thấy working_capital.sqlite (đặt H4B_REAL_DATA_DB)."
SKIP_PRACTICE_REASON = (
    "Thiếu file practice_set của BTC (không commit vào repo). "
    "Đặt H4B_PRACTICE_DIR trỏ tới thư mục chứa practice_t1_*.csv để chạy."
)
