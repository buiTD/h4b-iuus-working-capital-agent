"""docs/openapi.json is the published API contract (D7): it must match the running app."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import create_app

SPEC_PATH = Path(__file__).resolve().parents[1] / "docs" / "openapi.json"


def test_published_openapi_matches_app(synthetic_db_path: Path) -> None:
    live = create_app(db_path=synthetic_db_path).openapi()
    published = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    assert published == json.loads(json.dumps(live)), (
        "docs/openapi.json đã lệch với code. Chạy: python scripts/export_openapi.py"
    )


def test_contract_documents_errors_and_state_headers(synthetic_db_path: Path) -> None:
    spec = create_app(db_path=synthetic_db_path).openapi()
    assert "ErrorResponse" in spec["components"]["schemas"]
    stress = spec["paths"]["/api/v1/stress-test/{sme_id}"]["post"]
    assert {"403", "404", "422", "503"} <= set(stress["responses"])
    assert "X-H4B-Consent" in {p["name"] for p in stress["parameters"]}
    approve = spec["paths"]["/api/v1/review/sessions/{session_id}/approve"]["post"]
    assert "409" in approve["responses"]
    assert "X-H4B-Review-State" in {p["name"] for p in approve["parameters"]}
