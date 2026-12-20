"""Export the enriched OpenAPI contract to docs/openapi.json (run after changing the API)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.main import create_app  # noqa: E402

spec = create_app(db_path=ROOT / "backend" / "data" / "working_capital.sqlite").openapi()
target = ROOT / "docs" / "openapi.json"
target.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {target.relative_to(ROOT)} ({len(spec['paths'])} paths)")
