"""Smoke tests against the real hackathon SQLite dataset when present locally."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security.consent import ConsentStore

DEFAULT_REAL_DB = (
    Path(__file__).resolve().parents[2]
    / "ai-working-capital-financing"
    / "data"
    / "working_capital.sqlite"
)


def _locate_real_db() -> Path | None:
    env_path = os.environ.get("H4B_REAL_DATA_DB", "").strip()
    if env_path:
        candidate = Path(env_path).expanduser().resolve()
        return candidate if candidate.exists() else None
    if DEFAULT_REAL_DB.exists():
        return DEFAULT_REAL_DB
    return None


REAL_DB_PATH = _locate_real_db()

pytestmark = pytest.mark.skipif(
    REAL_DB_PATH is None,
    reason="Real working_capital.sqlite dataset is not present locally (e.g., in GitHub CI).",
)


@pytest.mark.parametrize(
    "sme_id",
    [
        "SME0009",  # Mandatory demo: market trading
        "SME1091",  # Mandatory demo: VPBank scope
        "SME0007",  # Mandatory demo: thin margin / do not borrow
        "SME0043",  # Edge case: USD bank account
        "SME0193",  # Edge case: CIC group 4 + overdue
        "SME1301",  # Edge case: household business
    ],
)
def test_real_dataset_mocks_and_reconciliation(
    sme_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert REAL_DB_PATH is not None
    monkeypatch.setenv("H4B_DATA_DB", str(REAL_DB_PATH))
    app = create_app(consent_store=ConsentStore())
    client = TestClient(app)

    assert client.post("/api/v1/consent", json={"sme_id": sme_id}).status_code == 201

    cic = client.get(f"/api/v1/mocks/cic/{sme_id}")
    assert cic.status_code == 200
    assert cic.json()["sme_id"] == sme_id
    assert "*" in cic.json()["ma_so_thue_masked"]

    core = client.get(f"/api/v1/mocks/core-banking/{sme_id}")
    assert core.status_code == 200
    core_data = core.json()
    assert core_data["all_vnd_reconciled"] is True
    assert all(r["difference_vnd"] == 0 for r in core_data["reconciliation"])

    einv = client.get(f"/api/v1/mocks/e-invoice/{sme_id}")
    assert einv.status_code == 200
    assert einv.json()["sme_id"] == sme_id
