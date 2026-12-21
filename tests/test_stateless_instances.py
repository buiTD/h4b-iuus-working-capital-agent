"""Serverless resilience: consent and review state survive a switch of server instance.

Each app below has its own consent/review store, like two Vercel instances that each own
a separate ``/tmp`` database. The browser carries signed tokens between them.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.test_cashflow import _seed_full_26_weeks
from tests.test_review import approval_payload

from app.main import create_app
from app.review.store import ReviewStore
from app.security.consent import ConsentStore

SME = "SME_TRADING"
SCOPES = ["core_banking", "cic", "e_invoice"]


def _instance(tmp_path: Path, name: str) -> TestClient:
    return TestClient(
        create_app(
            consent_store=ConsentStore(tmp_path / f"{name}_consent.sqlite"),
            review_store=ReviewStore(tmp_path / f"{name}_review.sqlite"),
        )
    )


@pytest.fixture()
def instances(synthetic_db_path: Path, tmp_path: Path) -> tuple[TestClient, TestClient]:
    _seed_full_26_weeks(synthetic_db_path)
    return _instance(tmp_path, "a"), _instance(tmp_path, "b")


def _grant(client: TestClient) -> str:
    r = client.post("/api/v1/consent", json={"sme_id": SME, "scopes": SCOPES})
    assert r.status_code == 201
    body = r.json()
    assert body["consent_token_header"] == "X-H4B-Consent"
    return body["consent_token"]


@pytest.mark.parametrize("mode", ["store", "token"])
def test_consent_token_is_honoured_by_another_instance(
    instances: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setenv("H4B_CONSENT_MODE", mode)
    a, b = instances
    token = _grant(a)

    # Instance B never saw the POST: without the token it must refuse.
    assert b.get(f"/api/v1/cashflow/forecast/{SME}").status_code == 403
    r = b.get(f"/api/v1/cashflow/forecast/{SME}", headers={"X-H4B-Consent": token})
    assert r.status_code == 200
    status = b.get(f"/api/v1/consent/{SME}/status", headers={"X-H4B-Consent": token}).json()
    assert status["all_granted"] is True
    assert status["consent_mode"] == mode


def test_token_mode_ignores_local_records_and_revocation_wins(
    instances: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("H4B_CONSENT_MODE", "token")
    a, b = instances
    token = _grant(a)
    headers = {"X-H4B-Consent": token}

    # Token mode: the local DB copy alone is not enough (it may be stale on this instance).
    assert a.get(f"/api/v1/cashflow/forecast/{SME}").status_code == 403
    assert a.get(f"/api/v1/cashflow/forecast/{SME}", headers=headers).status_code == 200

    # Revoke on B (which never saw the POST): the tombstone makes B refuse the token.
    revoked = b.post(f"/api/v1/consent/{SME}/revoke", headers=headers).json()
    assert revoked["revoked_count"] == 1
    assert b.get(f"/api/v1/cashflow/forecast/{SME}", headers=headers).status_code == 403
    listing = b.get(f"/api/v1/consent/{SME}", headers=headers).json()
    assert [record["revoked"] for record in listing] == [True]


def test_tampered_foreign_or_expired_tokens_are_ignored(
    instances: tuple[TestClient, TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = instances
    token = _grant(a)
    payload, sig = token.split(".")
    tampered = payload[:-2] + ("A" if payload[-2] != "A" else "B") + payload[-1] + "." + sig
    assert (
        b.get(f"/api/v1/cashflow/forecast/{SME}", headers={"X-H4B-Consent": tampered}).status_code
        == 403
    )
    # A token for one case never opens another case.
    assert b.get(
        "/api/v1/cashflow/forecast/SME_OTHER", headers={"X-H4B-Consent": token}
    ).status_code in {403, 404}
    # Expired.
    monkeypatch.setattr("app.security.consent.CONSENT_TOKEN_TTL_SECONDS", -1)
    expired = _grant(a)
    assert (
        b.get(f"/api/v1/cashflow/forecast/{SME}", headers={"X-H4B-Consent": expired}).status_code
        == 403
    )


def test_review_session_continues_on_another_instance(
    instances: tuple[TestClient, TestClient],
) -> None:
    a, b = instances
    consent = {"X-H4B-Consent": _grant(a)}

    plan = {"levers": [{"lever": "von_chu", "amount_vnd": 20_000_000}]}
    created = a.post(
        "/api/v1/review/sessions",
        json={"sme_id": SME, "created_by": "rm_an", "non_credit": plan},
        headers=consent,
    ).json()
    session_id = created["session_id"]
    state = created["state_token"]
    assert state

    # B has never seen this session.
    missing = b.post(
        f"/api/v1/review/sessions/{session_id}/submit", json={"actor": "rm_an"}, headers=consent
    )
    assert missing.status_code == 409

    submitted = b.post(
        f"/api/v1/review/sessions/{session_id}/submit",
        json={"actor": "rm_an"},
        headers={**consent, "X-H4B-Review-State": state},
    ).json()
    assert submitted["status"] == "in_review"
    created_flow = created["current_payload"]["analysis"]["forecast"]
    assert submitted["current_payload"]["analysis"]["forecast"] == created_flow

    # Back to A with B's newer token: A catches up instead of replaying old state.
    approved = a.post(
        f"/api/v1/review/sessions/{session_id}/approve",
        json=approval_payload("rm_lead"),
        headers={**consent, "X-H4B-Review-State": submitted["state_token"]},
    ).json()
    assert approved["status"] == "approved"
    assert approved["approved_revision"] == 1
    assert [e["action"] for e in approved["audit_trail"]] == ["create", "submit", "approve"]

    # A stale token never rolls the session back.
    again = a.get(
        f"/api/v1/review/sessions/{session_id}",
        headers={**consent, "X-H4B-Review-State": state},
    ).json()
    assert again["status"] == "approved"
    assert again["current_payload"]["analysis"]["sme_id"] == SME

    advisory = b.get(
        f"/api/v1/review/sessions/{session_id}/customer-advisory",
        headers={**consent, "X-H4B-Review-State": approved["state_token"]},
    )
    assert advisory.status_code == 200
    assert advisory.json()["exported_revision_no"] == 1
    assert advisory.json()["non_credit_actions"]


def test_review_state_token_still_requires_consent(
    instances: tuple[TestClient, TestClient],
) -> None:
    a, b = instances
    consent = {"X-H4B-Consent": _grant(a)}
    created = a.post(
        "/api/v1/review/sessions", json={"sme_id": SME, "created_by": "rm_an"}, headers=consent
    ).json()
    r = b.get(
        f"/api/v1/review/sessions/{created['session_id']}",
        headers={"X-H4B-Review-State": created["state_token"]},
    )
    assert r.status_code == 403
    assert r.json()["error"] == "CONSENT_REQUIRED"
