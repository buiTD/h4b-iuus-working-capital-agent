"""Tests for consent gating, RM review workflow, scenario reset, and customer export (T-45)."""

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
    assert body["approved_revision"] is None
    assert body["current_payload"]["analysis"]["sme_id"] == "SME_TRADING"
    return body["session_id"]


def approval_payload(actor: str, revision_no: int = 1) -> dict:
    return {
        "actor": actor,
        "revision_no": revision_no,
        "confirmations": {
            "funding_and_repayment": True,
            "risks_and_documents": True,
            "customer_summary": True,
        },
    }


def test_full_review_lifecycle_with_audit_trail_and_customer_export(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)

    # Customer export & publish must be blocked while in draft or in_review.
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )
    early = review_client.post(
        f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"}
    )
    assert early.status_code == 409

    r = review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    assert r.json()["status"] == "in_review"
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )

    approve_url = f"/api/v1/review/sessions/{session_id}/approve"
    missing = approval_payload("rm_binh")
    missing["confirmations"]["customer_summary"] = False
    assert review_client.post(approve_url, json=missing).status_code == 422
    assert review_client.post(approve_url, json=approval_payload("rm_binh", 2)).status_code == 409
    r = review_client.post(approve_url, json=approval_payload("rm_binh"))
    assert r.json()["status"] == "approved"
    assert r.json()["approved_revision"] == 1
    assert "bản tư vấn gửi khách" in r.json()["audit_trail"][-1]["reason"]

    # Approved revision is eligible for customer export.
    adv_approved = review_client.get(
        f"/api/v1/review/sessions/{session_id}/customer-advisory?sme_id=SME_TRADING"
    )
    assert adv_approved.status_code == 200
    assert adv_approved.json()["exported_revision_no"] == 1
    assert adv_approved.json()["approved_by"] == "rm_binh"
    assert "không phải kết quả thẩm định" in adv_approved.json()["disclaimer"]

    publish_url = f"/api/v1/review/sessions/{session_id}/publish"
    assert (
        review_client.post(publish_url, json={"actor": "rm_an", "revision_no": 2}).status_code
        == 409
    )
    r = review_client.post(publish_url, json={"actor": "rm_an", "revision_no": 1})
    body = r.json()
    assert body["status"] == "published"
    assert body["published_revision"] == 1

    adv_pub = review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory")
    assert adv_pub.status_code == 200
    assert adv_pub.json()["status"] == "published"
    assert adv_pub.json()["published_by"] == "rm_an"

    actions = [e["action"] for e in body["audit_trail"]]
    assert actions == ["create", "submit", "approve", "publish"]


def test_edit_after_approval_and_publish_resets_to_draft_and_blocks_export(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    review_client.post(
        f"/api/v1/review/sessions/{session_id}/approve", json=approval_payload("rm_an")
    )

    r = review_client.post(
        f"/api/v1/review/sessions/{session_id}/edit",
        json={"actor": "rm_an", "note": "Giảm số tiền theo stress-test", "amount_vnd": 150_000_000},
    )
    body = r.json()
    assert body["status"] == "draft"
    assert body["current_revision"] == 2
    assert body["approved_revision"] is None
    assert body["revisions"][1]["overrides"]["amount_vnd"] == 150_000_000

    # The reset session must go through review again before publishing or exporting.
    assert (
        review_client.post(
            f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"}
        ).status_code
        == 409
    )
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )

    # Re-submit, approve, publish, then edit after publish also resets cleanly.
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    review_client.post(
        f"/api/v1/review/sessions/{session_id}/approve", json=approval_payload("rm_an", 2)
    )
    review_client.post(f"/api/v1/review/sessions/{session_id}/publish", json={"actor": "rm_an"})

    adv_v2 = review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory")
    assert adv_v2.status_code == 200
    assert adv_v2.json()["exported_revision_no"] == 2
    assert adv_v2.json()["recommended_product"]["amount_vnd"] == 150_000_000
    assert adv_v2.json()["recommended_product"]["ready"] is False
    assert adv_v2.json()["recommended_product"]["estimated_cost_vnd"] is None

    r3 = review_client.post(
        f"/api/v1/review/sessions/{session_id}/edit",
        json={"actor": "rm_an", "note": "Điều chỉnh kỳ bổ sung", "amount_vnd": 140_000_000},
    )
    assert r3.json()["status"] == "draft"
    assert r3.json()["current_revision"] == 3
    assert r3.json()["approved_revision"] is None
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )


def test_scenario_change_resets_approval_and_exports_new_revision_after_reapproval(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    review_client.post(
        f"/api/v1/review/sessions/{session_id}/approve", json=approval_payload("rm_an")
    )

    r_scen = review_client.post(
        f"/api/v1/review/sessions/{session_id}/scenario?sme_id=SME_TRADING",
        json={
            "actor": "rm_an",
            "invoice_id": "AR-T-1",
            "delay_days": 14,
            "reason": "Khách siêu thị xin lùi hạn 14 ngày",
        },
    )
    assert r_scen.status_code == 200
    body = r_scen.json()
    assert body["status"] == "draft"
    assert body["current_revision"] == 2
    assert body["approved_revision"] is None
    assert body["current_payload"]["scenario"] == {"invoice_id": "AR-T-1", "delay_days": 14}
    assert body["audit_trail"][-1]["action"] == "scenario_change"

    # Must NOT export unapproved scenario revision
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )

    # Re-submit & re-approve rev 2 -> export succeeds with scenario_applied
    review_client.post(f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"})
    review_client.post(
        f"/api/v1/review/sessions/{session_id}/approve", json=approval_payload("rm_an", 2)
    )
    adv = review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory")
    assert adv.status_code == 200
    assert adv.json()["exported_revision_no"] == 2
    assert adv.json()["scenario_applied"] == {"invoice_id": "AR-T-1", "delay_days": 14}


def test_return_requires_reason_and_blocks_export(review_client: TestClient) -> None:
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
    assert (
        review_client.get(f"/api/v1/review/sessions/{session_id}/customer-advisory").status_code
        == 409
    )
    reasons = [e["reason"] for e in ok.json()["audit_trail"] if e["action"] == "return"]
    assert reasons == ["Cần chạy lại stress-test hóa đơn chính"]


def test_cross_customer_isolation_blocks_switching_profiles(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)
    review_client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_HKD", "scopes": ["core_banking", "cic", "e_invoice"]},
    )

    # Listing sessions for SME_HKD must never expose SME_TRADING sessions.
    hkd_list = review_client.get("/api/v1/review/sessions?sme_id=SME_HKD")
    assert hkd_list.status_code == 200
    assert hkd_list.json() == []

    trading_list = review_client.get("/api/v1/review/sessions?sme_id=SME_TRADING")
    assert trading_list.status_code == 200
    assert [s["session_id"] for s in trading_list.json()] == [session_id]

    # Accessing or mutating SME_TRADING session with ?sme_id=SME_HKD -> 403
    r_get = review_client.get(f"/api/v1/review/sessions/{session_id}?sme_id=SME_HKD")
    assert r_get.status_code == 403
    assert r_get.json()["error"] == "CROSS_CUSTOMER_ACCESS_DENIED"

    r_sub = review_client.post(
        f"/api/v1/review/sessions/{session_id}/submit?sme_id=SME_HKD",
        json={"actor": "rm_an"},
    )
    assert r_sub.status_code == 403
    assert r_sub.json()["error"] == "CROSS_CUSTOMER_ACCESS_DENIED"


def test_review_session_requires_active_consent_and_blocks_after_revoke(
    client: TestClient, synthetic_db_path: Path
) -> None:
    _seed_full_26_weeks(synthetic_db_path)

    # Missing consent -> 403
    r_no_consent = client.post(
        "/api/v1/review/sessions", json={"sme_id": "SME_TRADING", "created_by": "rm_an"}
    )
    assert r_no_consent.status_code == 403
    assert r_no_consent.json()["error"] == "CONSENT_REQUIRED"

    # Grant consent, create & submit session
    c_resp = client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_TRADING", "scopes": ["core_banking", "cic", "e_invoice"]},
    )
    assert c_resp.status_code == 201
    consent_id = c_resp.json()["consent_id"]

    sess_id = client.post(
        "/api/v1/review/sessions", json={"sme_id": "SME_TRADING", "created_by": "rm_an"}
    ).json()["session_id"]
    client.post(f"/api/v1/review/sessions/{sess_id}/submit", json={"actor": "rm_an"})

    # Revoke consent -> approve must fail with 403 CONSENT_REQUIRED
    rev = client.post(f"/api/v1/consent/SME_TRADING/{consent_id}/revoke")
    assert rev.status_code == 200
    assert rev.json()["revoked"] is True

    r_app_blocked = client.post(
        f"/api/v1/review/sessions/{sess_id}/approve", json=approval_payload("rm_an")
    )
    assert r_app_blocked.status_code == 403
    assert r_app_blocked.json()["error"] == "CONSENT_REQUIRED"
    assert client.get(f"/api/v1/review/sessions/{sess_id}").status_code == 403
    assert client.get("/api/v1/review/sessions?sme_id=SME_TRADING").status_code == 403
    assert (
        client.post(
            f"/api/v1/review/sessions/{sess_id}/return",
            json={"actor": "rm_an", "reason": "Kiểm tra lại dữ liệu nguồn"},
        ).status_code
        == 403
    )

    # Re-grant consent -> approve succeeds, revoke again -> customer-advisory blocked
    c2 = client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_TRADING", "scopes": ["core_banking", "cic", "e_invoice"]},
    ).json()["consent_id"]
    assert (
        client.post(
            f"/api/v1/review/sessions/{sess_id}/approve", json=approval_payload("rm_an")
        ).status_code
        == 200
    )
    client.post(f"/api/v1/consent/SME_TRADING/{c2}/revoke")
    assert client.get(f"/api/v1/review/sessions/{sess_id}/customer-advisory").status_code == 403


def test_review_guardrails_block_banned_phrases_and_mask_pii(
    review_client: TestClient,
) -> None:
    session_id = _create_session(review_client)

    banned = review_client.post(
        f"/api/v1/review/sessions/{session_id}/edit",
        json={
            "actor": "rm_an",
            "note": "Hồ sơ đã duyệt khoản vay, chắc chắn giải ngân tuần sau",
            "amount_vnd": 150_000_000,
        },
    )
    assert banned.status_code == 409
    assert banned.json()["error"] == "REVIEW_WORKFLOW_ERROR"

    pii_edit = review_client.post(
        f"/api/v1/review/sessions/{session_id}/edit",
        json={
            "actor": "rm_an",
            "note": "Đối chiếu MST SYN0000101 và TK 880010101 trước khi trình",
            "amount_vnd": 150_000_000,
        },
    )
    assert pii_edit.status_code == 200
    saved_note = pii_edit.json()["revisions"][1]["note"]
    assert "SYN0000101" not in saved_note
    assert "880010101" not in saved_note
    assert "[TAX_ID_MASKED]" in saved_note
    assert "[ACCOUNT_****0101]" in saved_note
