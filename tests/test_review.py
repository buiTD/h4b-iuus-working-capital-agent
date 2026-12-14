"""Tests for the RM review & approval workflow with audit trail (BR-10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks

from app.main import create_app
from app.review.store import ReviewStore
from app.security.consent import ConsentStore


@pytest.fixture()
def review_client(synthetic_db_path: Path, tmp_path: Path) -> TestClient:
    """TestClient wired to the synthetic dataset and an isolated review DB."""
    _seed_full_26_weeks(synthetic_db_path)
    app = create_app(
        consent_store=ConsentStore(),
        review_store=ReviewStore(tmp_path / "h4b_app_test.sqlite"),
    )
    client = TestClient(app)
    client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_TRADING", "scopes": ["core_banking", "cic", "e_invoice"]},
    )
    return client


def _create_session(client: TestClient) -> str:
    r = client.post(
        "/api/v1/review/sessions", json={"sme_id": "SME_TRADING", "created_by": "rm_an"}
    )
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "draft"
    assert body["current_revision"] == 1
    assert body["current_payload"]["analysis"]["sme_id"] == "SME_TRADING"
    return body["session_id"]


def test_full_review_lifecycle_with_audit_trail(review_client: TestClient) -> None:
    session_id = _create_session(review_client)

    # Publish is impossible before approval.
    early = review_client.post(
        f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"}
    )
    assert early.status_code == 409

    r = review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    assert r.json()["status"] == "in_review"

    r = review_client.post(f"/api/v1/review/sessions/{session_id}/approve", json={"actor": "rm_an"})
    assert r.json()["status"] == "approved"

    r = review_client.post(f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"})
    body = r.json()
    assert body["status"] == "published"
    assert body["published_revision"] == 1

    actions = [e["action"] for e in body["audit_trail"]]
    assert actions == ["create", "submit", "approve", "publish"]


def test_edit_after_approval_resets_to_draft_with_new_revision(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    review_client.post(f"/api/v1/review/sessions/{session_id}/approve", json={"actor": "rm_an"})

    r = review_client.post(
        f"/api/v1/review/sessions/{session_id}/edit",
        json={"actor": "rm_an", "note": "Giảm số tiền theo stress-test", "amount_vnd": 150_000_000},
    )
    body = r.json()
    assert body["status"] == "draft"
    assert body["current_revision"] == 2
    assert body["revisions"][1]["overrides"]["amount_vnd"] == 150_000_000

    # The reset session must go through review again before publishing.
    blocked = review_client.post(
        f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"}
    )
    assert blocked.status_code == 409


def test_return_requires_reason(review_client: TestClient) -> None:
    session_id = _create_session(review_client)
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})

    no_reason = review_client.post(
        f"/api/v1/review/sessions/{session_id}/return", json={"actor": "rm_an", "reason": ""}
    )
    assert no_reason.status_code == 409

    ok = review_client.post(
        f"/api/v1/review/sessions/{session_id}/return",
        json={"actor": "rm_an", "reason": "Cần chạy lại stress-test hóa đơn chính"},
    )
    assert ok.json()["status"] == "returned"
    reasons = [e["reason"] for e in ok.json()["audit_trail"] if e["action"] == "return"]
    assert reasons == ["Cần chạy lại stress-test hóa đơn chính"]


def test_review_session_requires_consent(client: TestClient, synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    r = client.post(
        "/api/v1/review/sessions", json={"sme_id": "SME_TRADING", "created_by": "rm_an"}
    )
    assert r.status_code == 403
