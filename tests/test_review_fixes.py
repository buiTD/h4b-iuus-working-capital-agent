"""Regression tests for the E2E report fixes (B4–B7, B10, B12, B16)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_review import _create_session, approval_payload, review_client  # noqa: F401  (fixture)

from app.formatting import fmt_dec, fmt_int, fmt_pct
from app.llm.guardrails import validate_scenario_payload
from app.review.store import ReviewStore, ReviewWorkflowError

BASE = "/api/v1/review/sessions"


def _go(client: TestClient, sid: str, action: str, actor: str = "rm_an") -> dict:
    payload = {"actor": actor}
    if action == "approve":
        current = client.get(f"{BASE}/{sid}").json()["current_revision"]
        payload = approval_payload(actor, current)
    r = client.post(f"{BASE}/{sid}/{action}", json=payload)
    assert r.status_code == 200, r.text
    return r.json()


def test_customer_note_comes_from_edit_not_internal_scenario_reason(
    review_client: TestClient,  # noqa: F811
) -> None:
    sid = _create_session(review_client)
    edit = review_client.post(
        f"{BASE}/{sid}/edit",
        json={"actor": "rm_an", "note": "Ưu tiên giải ngân theo đợt", "amount_vnd": 150_000_000},
    )
    assert edit.status_code == 200
    scen = review_client.post(
        f"{BASE}/{sid}/scenario?sme_id=SME_TRADING",
        json={
            "actor": "rm_an",
            "invoice_id": "AR-T-1",
            "delay_days": 14,
            "reason": "Nội bộ: khách siêu thị có thể chậm",
        },
    )
    assert scen.status_code == 200
    # B5: the RM amount survives a scenario change.
    assert scen.json()["current_payload"]["overrides"]["amount_vnd"] == 150_000_000

    _go(review_client, sid, "submit")
    _go(review_client, sid, "approve")
    adv = review_client.get(f"{BASE}/{sid}/customer-advisory").json()
    assert adv["rm_note"] == "Ưu tiên giải ngân theo đợt"
    assert "Nội bộ" not in adv["rm_note"]
    assert adv["recommended_product"] is None or adv["recommended_product"]["amount_vnd"] == (
        150_000_000
    )


def test_no_op_changes_are_rejected_with_reason_code(
    review_client: TestClient,  # noqa: F811
) -> None:
    sid = _create_session(review_client)
    same = review_client.post(
        f"{BASE}/{sid}/scenario?sme_id=SME_TRADING",
        json={"actor": "rm_an", "invoice_id": None, "delay_days": None},
    )
    assert same.status_code == 409
    assert same.json()["reason_code"] == "NO_CHANGE"

    empty_edit = review_client.post(f"{BASE}/{sid}/edit", json={"actor": "rm_an", "note": ""})
    assert empty_edit.status_code == 409
    assert empty_edit.json()["reason_code"] == "NO_CHANGE"

    banned = review_client.post(
        f"{BASE}/{sid}/edit",
        json={"actor": "rm_an", "note": "Cam kết chắc chắn được duyệt vay"},
    )
    assert banned.status_code == 409
    assert banned.json()["reason_code"] == "BANNED_PHRASE"


def test_published_advisory_stays_viewable_after_new_draft(
    review_client: TestClient,  # noqa: F811
) -> None:
    sid = _create_session(review_client)
    for action in ("submit", "approve", "publish"):
        _go(review_client, sid, action)

    edit = review_client.post(
        f"{BASE}/{sid}/edit", json={"actor": "rm_an", "note": "Điều chỉnh kỳ sau"}
    )
    assert edit.json()["status"] == "draft"
    assert review_client.get(f"{BASE}/{sid}/customer-advisory").status_code == 409

    sent = review_client.get(f"{BASE}/{sid}/customer-advisory?revision=published")
    assert sent.status_code == 200
    assert sent.json()["exported_revision_no"] == 1
    assert sent.json()["status"] == "published"
    assert sent.json()["published_by"] == "rm_an"

    fresh = _create_session(review_client)
    never = review_client.get(f"{BASE}/{fresh}/customer-advisory?revision=published")
    assert never.status_code == 409
    assert never.json()["reason_code"] == "NOT_PUBLISHED"


def test_approval_records_missing_documents_in_audit(tmp_path: Path) -> None:
    store = ReviewStore(tmp_path / "app.sqlite")
    session = store.create_session("SME_X", "rm_an", {"decision": "conditional_financing"})
    store.act(session.session_id, "submit", "rm_an")
    approved = store.act(
        session.session_id,
        "approve",
        "rm_binh",
        missing_documents=["Tờ khai thuế 12 tháng gần nhất"],
    )
    assert "Tờ khai thuế 12 tháng gần nhất" in approved.audit_trail[-1].reason


def test_four_eyes_is_opt_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = ReviewStore(tmp_path / "app.sqlite")
    sid = store.create_session("SME_X", "rm_an", {}).session_id
    store.act(sid, "submit", "rm_an")
    monkeypatch.setenv("H4B_REVIEW_FOUR_EYES", "1")
    with pytest.raises(ReviewWorkflowError) as exc:
        store.act(sid, "approve", "RM_AN")
    assert exc.value.reason_code == "FOUR_EYES"
    assert store.act(sid, "approve", "rm_binh").status == "approved"


def test_same_case_invoice_outside_candidates_gets_accurate_message() -> None:
    with pytest.raises(ValueError, match="thuộc hồ sơ nhưng không nằm trong danh sách"):
        validate_scenario_payload(
            {"invoice_id": "AR-SME0009-0059", "delay_days": 10},
            ["AR-SME0009-0057"],
            sme_id="SME0009",
        )
    with pytest.raises(ValueError, match="không thuộc hồ sơ đang phân tích"):
        validate_scenario_payload(
            {"invoice_id": "AR-SME1091-0001", "delay_days": 10},
            ["AR-SME0009-0057"],
            sme_id="SME0009",
        )


def test_vietnamese_number_formatting() -> None:
    assert fmt_int(1_651_126_540) == "1.651.126.540"
    assert fmt_dec(-9.9, 2) == "-9,90"
    assert fmt_dec(12345.678, 1) == "12.345,7"
    assert fmt_pct(0.02) == "2%"
    assert fmt_pct(0.1036, 2) == "10,36%"
