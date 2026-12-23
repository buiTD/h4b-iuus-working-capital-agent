"""Regression coverage for role separation, evidence, and cross-instance workspace state."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from app.llm.budget import reserve_attempt
from app.llm.client import LLMTimeoutError
from app.llm.models import ModelUsage
from app.llm.trace_store import ScenarioTraceStore
from app.main import create_app
from app.review.models import ReviewSessionOut
from app.security.access import Credentials, access_store
from app.workspace import HandoverFact, prioritize_handover, published_handover_facts

SME = "SME0009"
INVOICE = "AR-SME0009-0055"
CONFIRMATIONS = {
    "funding_and_repayment": True,
    "risks_and_documents": True,
    "customer_summary": True,
}
PASSWORD = "local-fixture-passphrase"


@pytest.fixture(params=["sqlite", "postgres"])
def workspace_database(monkeypatch, tmp_path, request):
    monkeypatch.setenv("H4B_CONSENT_MODE", "token")
    monkeypatch.setenv("H4B_AUTH_MODE", "required")
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    if request.param == "sqlite":
        monkeypatch.delenv("H4B_APP_DATABASE_URL", raising=False)
        location = str(tmp_path / "workspace.sqlite")
        monkeypatch.setenv("H4B_APP_DB", location)
        yield location
        return
    dsn = os.getenv("H4B_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set H4B_TEST_POSTGRES_DSN for the PostgreSQL integration tests.")
    schema = f"h4b_test_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True) as control:
        control.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        separator = "&" if "?" in dsn else "?"
        location = dsn + separator + urlencode({"options": f"-csearch_path={schema}"})
        monkeypatch.setenv("H4B_APP_DATABASE_URL", location)
        try:
            yield location
        finally:
            control.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def workspace_clients(workspace_database):
    dataset = os.getenv("H4B_REAL_DATA_DB")
    if not dataset:
        pytest.skip("Set H4B_REAL_DATA_DB to use the official dataset.")
    a, b = (
        TestClient(create_app(db_path=Path(dataset))),
        TestClient(create_app(db_path=Path(dataset))),
    )
    for username, role in (
        ("fixture_rm", "rm"),
        ("fixture_reviewer", "reviewer"),
        ("fixture_admin", "admin"),
    ):
        assert access_store().create_user(Credentials(username=username, password=PASSWORD), role)
    tokens = {}
    for username in ("fixture_rm", "fixture_reviewer", "fixture_admin"):
        login = a.post("/api/v1/auth/session", json={"username": username, "password": PASSWORD})
        assert login.status_code == 200, login.text
        assert login.json()["identity"] == {
            "username": username,
            "role": username.removeprefix("fixture_"),
            "cases": [],
            "workspace_storage": "shared" if workspace_database.startswith("postgres") else "local",
        }
        tokens[username] = {"Authorization": f"Bearer {login.json()['token']}"}
    rm, reviewer, admin = (
        tokens[name] for name in ("fixture_rm", "fixture_reviewer", "fixture_admin")
    )
    for username in ("fixture_rm", "fixture_reviewer"):
        response = a.post(
            "/api/v1/auth/assignments", headers=admin, json={"username": username, "sme_id": SME}
        )
        assert response.status_code == 200, response.text
    return a, b, rm, reviewer, admin


def test_ai_cache_dashboard_is_aggregated_and_admin_only(workspace_clients, workspace_database):
    a, b, rm, reviewer, admin = workspace_clients
    path = "/api/v1/advisory/cache-metrics"
    assert a.get(path).status_code == 401
    assert a.get(path, headers=rm).status_code == 403
    assert a.get(path, headers=reviewer).status_code == 403
    assert a.get(path, headers=admin).json()["models"] == []
    traces = ScenarioTraceStore(workspace_database)
    for provider, base, cached, total in [
        ("deepseek", 200, 50, 200),
        ("deepseek", 100, 0, 100),
        ("deepseek", 900, None, 900),
        ("anthropic", 10, 20, None),
        ("anthropic", 10, 20, 100),
    ]:
        traces.record(
            sme_id=SME,
            question="Private fixture question",
            mode="llm",
            status="success",
            model_name="fixture",
            action="explain",
            latency_ms=2,
            model_usage=ModelUsage(
                provider=provider,
                model="fixture",
                prompt_bytes=50,
                input_tokens=base,
                cached_input_tokens=cached,
                cache_total_input_tokens=total,
            ),
        )
    response = b.get(path, headers=admin)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "private, no-store"
    rows = {item["provider"]: item for item in response.json()["models"]}
    assert rows["deepseek"] == {
        "provider": "deepseek",
        "model": "fixture",
        "observed_calls": 3,
        "measured_calls": 2,
        "hit_calls": 1,
        "input_tokens": 300,
        "cached_input_tokens": 50,
    }
    assert rows["anthropic"]["measured_calls"] == 1
    assert rows["anthropic"]["input_tokens"] == 100
    assert "Private fixture question" not in response.text
    assert SME not in response.text


def test_workspace_role_assignment_publication_and_consent(workspace_clients):
    a, b, rm, reviewer, admin = workspace_clients
    grant = {"sme_id": SME}
    endpoint = f"/api/v1/cashflow/analyze/{SME}"
    assert a.get("/api/v1/auth/me").status_code == 401
    assert a.get("/api/v1/auth/me", headers=rm).json()["cases"] == [SME]
    assert a.get("/api/v1/auth/assignments", headers=rm).status_code == 403
    assert a.get("/api/v1/auth/assignments", headers=reviewer).status_code == 403
    assert a.get("/api/v1/auth/assignments", headers=admin).json() == [
        {"username": "fixture_reviewer", "role": "reviewer", "cases": [SME]},
        {"username": "fixture_rm", "role": "rm", "cases": [SME]},
    ]
    assert (
        a.post(
            "/api/v1/auth/session", json={"username": "fixture_rm", "password": "wrong"}
        ).status_code
        == 401
    )
    assert a.post("/api/v1/consent", headers=reviewer, json=grant).status_code == 403
    assert a.post("/api/v1/consent", headers=rm, json={"sme_id": "SME1091"}).status_code == 403
    assert (
        a.post(
            "/api/v1/auth/assignments",
            headers=rm,
            json={"username": "fixture_rm", "sme_id": "SME1091"},
        ).status_code
        == 403
    )
    assert b.get(endpoint.replace(SME, "SME1091"), headers=rm).status_code == 403
    assert b.get(endpoint, headers=admin).status_code == 403
    assert b.get(endpoint, headers=rm).json()["error"] == "CONSENT_REQUIRED"
    consent = a.post("/api/v1/consent", headers=rm, json=grant)
    assert consent.status_code == 201
    analysis = b.get(endpoint, headers=reviewer).json()
    assert analysis["forecast"]["funding_need_26w_vnd"] == 5_306_000_000
    pricing = analysis["top_option"]["pricing_evidence"]
    assert (
        pricing["interest_vnd"] + pricing["fee_vnd"] == analysis["top_option"]["estimated_cost_vnd"]
    )
    assert analysis["top_option"]["score_evidence"]["total"] == analysis["top_option"]["score"]

    created = a.post("/api/v1/review/sessions", headers=rm, json={**grant, "created_by": "spoofed"})
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["created_by"] == "fixture_rm"
    assert draft["revisions"][0]["snapshot"]["funding_need_vnd"] == 5_306_000_000
    session = f"/api/v1/review/sessions/{draft['session_id']}"
    assert b.get(session, headers=reviewer).status_code == 422
    assert b.get(session, headers=reviewer, params=grant).status_code == 200
    actor = {"actor": "fake_rm"}
    assert a.post(f"{session}/submit", params=grant, headers=rm, json=actor).status_code == 200
    approve = {**actor, "revision_no": 1, "confirmations": CONFIRMATIONS}
    assert b.post(f"{session}/approve", params=grant, headers=rm, json=approve).status_code == 403
    approved = b.post(f"{session}/approve", params=grant, headers=reviewer, json=approve)
    assert approved.status_code == 200
    entry = approved.json()["audit_trail"][-1]
    assert entry["actor"] == "fixture_reviewer" and "Người duyệt đã kiểm tra" in entry["reason"]
    assert (
        a.post(
            f"{session}/publish", params=grant, headers=rm, json={**actor, "revision_no": 1}
        ).status_code
        == 200
    )
    before = b.get(
        f"{session}/customer-advisory", params={**grant, "revision_no": 1}, headers=reviewer
    )
    assert before.status_code == 200, before.text
    assert before.json()["approved_by"] == "fixture_reviewer"
    changed = a.post(
        f"{session}/edit", params=grant, headers=rm, json={**actor, "amount_vnd": 100_000_000}
    )
    assert changed.json()["status"] == "draft"
    assert changed.json()["revisions"][1]["snapshot"]["estimated_cost_vnd"] is None
    after = b.get(
        f"{session}/customer-advisory", params={**grant, "revision_no": 1}, headers=reviewer
    )
    assert after.json() == before.json()
    handover = b.post(f"/api/v1/workspace/{SME}/handover", headers=reviewer).json()
    published = [fact for fact in handover["facts"] if fact["source"] == "history"]
    assert published and {fact["reference"] for fact in published} == {f"{draft['session_id']}@1"}
    assert any("5,306,000,000" in fact["text"] for fact in published)
    assert any("Chi phí ước tính theo bản đã chốt" in fact["text"] for fact in published)
    assert not any("100,000,000" in fact["text"] for fact in published)
    assert (
        b.get(
            f"{session}/customer-advisory", params={**grant, "revision_no": 2}, headers=reviewer
        ).status_code
        == 409
    )
    assert a.delete("/api/v1/auth/session", headers=reviewer).status_code == 200
    assert b.delete("/api/v1/auth/session", headers=reviewer).status_code == 401
    assert b.get(endpoint, headers=reviewer).status_code == 401
    assert a.post(f"/api/v1/consent/{SME}/revoke", headers=rm).status_code == 200
    stale = {**rm, "X-H4B-Consent": consent.json()["consent_token"]}
    assert b.get(endpoint, headers=stale).json()["error"] == "CONSENT_REQUIRED"
    assert b.post(f"/api/v1/workspace/{SME}/handover", headers=stale).status_code == 403


def test_scenarios_portfolio_events_and_mock_dependencies(workspace_clients):
    a, b, rm, reviewer, _ = workspace_clients
    path = f"/api/v1/workspace/{SME}"
    analysis_url = f"/api/v1/cashflow/analyze/{SME}"
    portfolio_url = "/api/v1/workspace/portfolio"
    initial = b.get(portfolio_url, headers=rm).json()
    assert initial["assigned"] == 1
    assert initial["visible_financial_cases"] == 0
    assert initial["cases"][0]["funding_need_vnd"] is None
    mock = f"/api/v1/mocks/cic/{SME}"
    assert a.get(mock, params={"simulation": "timeout"}, headers=rm).status_code == 403
    assert a.post("/api/v1/consent", headers=rm, json={"sme_id": SME}).status_code == 201
    before = a.get(analysis_url, headers=rm).json()
    assert b.get(portfolio_url, headers=rm).json()["shortage_within_30_days"] == 1
    for simulation, status in (
        ("timeout_once", 200),
        ("timeout", 504),
        ("conflict", 409),
        ("stale", 409),
        ("unavailable", 503),
    ):
        result = b.get(mock, params={"simulation": simulation}, headers=rm)
        assert result.status_code == status
        if simulation == "timeout_once":
            assert result.headers["X-H4B-Mock-Attempts"] == "2"

    delay = {"invoice_id": INVOICE, "delay_days": 14}
    saved = a.post(f"{path}/scenarios", headers=rm, json=delay)
    assert saved.status_code == 201, saved.text
    assert b.get(f"{path}/scenarios", headers=reviewer).json()[0]["inputs"]["delay_days"] == 14
    assert b.post(f"{path}/scenarios", headers=reviewer, json=delay).status_code == 403
    doc = next(item["ma_ho_so"] for item in before["checklist"] if not item["missing"])
    for event in (
        {"kind": "invoice_delayed", **delay},
        {"kind": "payment_received", "invoice_id": INVOICE},
        {"kind": "unexpected_expense", "amount_vnd": 900_000_000, "week": 1},
        {"kind": "revenue_decline", "percent": 20, "week": 1},
        {"kind": "credit_changed", "credit_group": 5},
        {"kind": "document_expired", "document_code": doc},
    ):
        response = a.post(f"{path}/events", json=event, headers=rm)
        assert response.status_code == 201, response.text
        alert = response.json()
        assert alert["simulated"] is True and alert["before"]["funding_need_vnd"] == 5_306_000_000
        assert alert["funding_delta_vnd"] == alert["after"]["funding_need_vnd"] - 5_306_000_000
        if event["kind"] == "invoice_delayed":
            assert alert["severity"] == "critical"
            assert alert["prior_amount_shortfall_vnd"] == 729_000_000
            assert alert["before"]["product_id"] == alert["after"]["product_id"] == "P-MB-WC"
            assert alert["after"]["ready"] is True
        if event["kind"] == "unexpected_expense":
            assert alert["funding_delta_vnd"] >= 900_000_000
        if event["kind"] == "document_expired":
            assert (
                len(alert["after"]["missing_documents"])
                == len(alert["before"]["missing_documents"]) + 1
            )
    assert b.get(analysis_url, headers=rm).json() == before
    alerts = b.get(f"{path}/alerts", headers=reviewer).json()
    assert len(alerts) == 6
    mark = f"{path}/alerts/{alerts[0]['alert_id']}/acknowledge"
    assert b.post(mark, headers=reviewer).status_code == 403
    assert b.post(mark, headers=rm).json()["resolved_by"] == "fixture_rm"
    assert b.get(portfolio_url, headers=rm).json()["needs_reassessment"] == 1
    for mode in ("summary", "changes", "pending", "handover"):
        snapshot = b.post(f"{path}/handover", params={"mode": mode}, headers=reviewer).json()
        assert not snapshot["llm_used"] and snapshot["facts"]
        assert all(fact["reference"] for fact in snapshot["facts"])
        assert not any(fact["source"] == "history" for fact in snapshot["facts"])
        if mode in {"changes", "pending", "handover"}:
            assert any(fact["source"] == "alerts" for fact in snapshot["facts"])
    assert b.get(f"{path}/productivity", headers=rm).json()["median_elapsed_minutes"] is None
    assert a.post(f"{path}/events", json={"kind": "consent_revoked"}, headers=rm).status_code == 201
    assert b.get(f"{path}/alerts", headers=rm).status_code == 403
    assert b.get(portfolio_url, headers=rm).json()["visible_financial_cases"] == 0


@pytest.mark.parametrize("order", [[1, 0], [0], [0, 0], None])
def test_handover_model_prioritizes_only_verified_facts(order):
    facts = [
        HandoverFact(source="analysis", reference=SME, text="VND 5,306,000,000"),
        HandoverFact(source="alerts", reference="AL-example", text="Review a simulated alert."),
    ]
    client = Mock(is_configured=True, model_name="stub", last_usage=None)
    traces = Mock()
    if order is None:
        client.complete_json.side_effect = LLMTimeoutError("fixture timeout")
    else:
        client.complete_json.return_value = {"order": order}
    result = prioritize_handover(facts, "handover", sme_id=SME, traces=traces, client=client)
    messages = client.complete_json.call_args.args[0]
    assert messages[1]["content"] == "handover: 0=analysis, 1=alerts"
    accepted = order == [1, 0]
    assert result.llm_used is accepted
    assert result.facts == (facts[::-1] if accepted else facts)
    assert traces.record.call_args.kwargs["status"] == (
        "success" if accepted else "fallback_success"
    )


def test_published_handover_keeps_saved_delay_and_non_credit_assumptions():
    session = ReviewSessionOut.model_validate(
        {
            "session_id": "session",
            "sme_id": SME,
            "status": "published",
            "current_revision": 1,
            "created_by": "rm",
            "created_at": "2026-12-22",
            "revisions": [
                {
                    "revision_id": "rev",
                    "revision_no": 1,
                    "note": "",
                    "created_by": "rm",
                    "created_at": "2026-12-22",
                    "snapshot": {
                        "funding_need_vnd": 5_535_000_000,
                        "amount_vnd": 5_535_000_000,
                        "estimated_cost_vnd": 260_000_000,
                        "invoice_id": INVOICE,
                        "delay_days": 14,
                        "non_credit": {"levers": [{"lever": "von_chu", "amount_vnd": 500_000_000}]},
                        "non_credit_actions": ["Bổ sung vốn chủ 500 triệu đồng."],
                    },
                }
            ],
        }
    )
    facts = published_handover_facts(session, 1, 5_306_000_000)
    assert {fact.reference for fact in facts} == {"session@1"}
    text = " ".join(fact.text for fact in facts)
    assert "+229,000,000" in text and "260,000,000" in text
    assert INVOICE in text and "14 ngày" in text and "500 triệu đồng" in text


def test_two_workers_share_provider_budget(workspace_database):
    with ThreadPoolExecutor(max_workers=4) as pool:
        permits = list(
            pool.map(
                lambda _: reserve_attempt(workspace_database, per_minute=2, per_day=4), range(4)
            )
        )
    assert sum(permits) == 2
