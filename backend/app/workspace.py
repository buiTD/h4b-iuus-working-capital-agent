"""Portfolio, verified monitoring snapshots, and source-linked case handover."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis, FinancialShock, OptimizeRequest
from app.llm.client import LLMClient
from app.llm.trace_store import ScenarioTraceStore
from app.review.models import ReviewSessionOut, ReviewSnapshot
from app.runtime_db import RuntimeStore
from app.stress.models import StressTestRequest, StressTestResponse

EventKind = Literal[
    "invoice_delayed",
    "payment_received",
    "unexpected_expense",
    "revenue_decline",
    "credit_changed",
    "document_expired",
    "consent_revoked",
]
HandoverMode = Literal["summary", "changes", "pending", "handover"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_scenarios (
    scenario_id TEXT PRIMARY KEY,
    sme_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workspace_scenarios_case ON workspace_scenarios(sme_id, created_at);
CREATE TABLE IF NOT EXISTS workspace_alerts (
    alert_id TEXT PRIMARY KEY,
    sme_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_by TEXT,
    resolved_at TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workspace_alerts_case ON workspace_alerts(sme_id, created_at);
"""


class SavedScenario(BaseModel):
    scenario_id: str
    created_at: str
    actor: str
    inputs: StressTestRequest
    result: StressTestResponse


class MonitoringEvent(BaseModel):
    kind: EventKind
    invoice_id: str | None = Field(default=None, max_length=64)
    delay_days: int | None = Field(default=None, ge=1, le=28)
    amount_vnd: int | None = Field(default=None, ge=1, le=100_000_000_000)
    week: int = Field(default=1, ge=1, le=26)
    percent: int | None = Field(default=None, ge=1, le=100)
    credit_group: int | None = Field(default=None, ge=1, le=5)
    document_code: str | None = Field(default=None, max_length=40)


class WorkspaceAlert(BaseModel):
    alert_id: str
    sme_id: str
    simulated: Literal[True] = True
    created_at: str
    actor: str
    event: MonitoringEvent
    severity: Literal["critical", "high", "medium", "low"]
    explanation: str
    baseline_session: str | None = None
    baseline_revision: int | None = None
    before: ReviewSnapshot | None = None
    after: ReviewSnapshot | None = None
    funding_delta_vnd: int | None = None
    prior_amount_shortfall_vnd: int | None = None
    cost_delta_vnd: int | None = None
    resolved_by: str | None = None
    resolved_at: str | None = None


class PortfolioCase(BaseModel):
    sme_id: str
    consented: bool = False
    funding_need_vnd: int | None = None
    shortage_within_30_days: bool | None = None
    awaiting_review: bool | None = None
    missing_documents: bool | None = None
    repayment_warning: bool | None = None
    open_alerts: int | None = None
    unavailable: bool = False


class PortfolioOut(BaseModel):
    assigned: int
    offset: int
    next_offset: int | None
    cases: list[PortfolioCase]
    visible_financial_cases: int
    shortage_within_30_days: int
    awaiting_review: int
    missing_documents: int
    repayment_warning: int
    needs_reassessment: int


@lru_cache(maxsize=256)
def portfolio_baseline(db_path: Path, _dataset_revision: int, sme_id: str) -> PortfolioCase:
    """Cache the static BTC baseline only. Assignments, consent and alerts are read live."""
    result = CashflowAnalysisEngine(db_path).analyze(sme_id)
    flow = result.forecast
    cutoff = date.fromisoformat(flow.weeks[0].start) + timedelta(days=29)
    return PortfolioCase(
        sme_id=sme_id,
        funding_need_vnd=flow.funding_need_26w_vnd,
        shortage_within_30_days=any(
            date.fromisoformat(week.end) <= cutoff and week.balance_vnd < 0 for week in flow.weeks
        ),
        missing_documents=bool(result.missing_credit_docs),
        repayment_warning=bool(
            flow.funding_need_26w_vnd and (result.top_option is None or not result.top_option.ready)
        ),
    )


class ProductivityOut(BaseModel):
    started_sessions: int
    published_sessions: int
    published_completion_count: int
    median_elapsed_minutes: float | None
    revisions: int
    ai_traces_in_sample: int
    provider_calls_in_sample: int
    sample_limit: int = 100


class HandoverFact(BaseModel):
    source: Literal["analysis", "history", "alerts"]
    reference: str
    text: str


class HandoverOut(BaseModel):
    mode: HandoverMode
    llm_used: bool
    facts: list[HandoverFact]


class WorkspaceStore:
    def __init__(self, location: str) -> None:
        self._db = RuntimeStore(location, SCHEMA, named_rows=True)

    def save_scenario(
        self, actor: str, inputs: StressTestRequest, result: StressTestResponse
    ) -> SavedScenario:
        saved = SavedScenario(
            scenario_id=f"SC-{uuid4().hex}",
            created_at=datetime.now(UTC).isoformat(),
            actor=actor,
            inputs=inputs,
            result=result,
        )
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO workspace_scenarios VALUES (?, ?, ?, ?)",
                (
                    saved.scenario_id,
                    result.sme_id,
                    saved.created_at,
                    saved.model_dump_json(),
                ),
            )
        return saved

    def scenarios(self, sme_id: str) -> list[SavedScenario]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT payload FROM workspace_scenarios WHERE sme_id = ? "
                "ORDER BY created_at DESC, scenario_id LIMIT 16",
                (sme_id,),
            ).fetchall()
        return [SavedScenario.model_validate_json(row["payload"]) for row in rows]

    def save_alert(self, alert: WorkspaceAlert) -> WorkspaceAlert:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO workspace_alerts (alert_id, sme_id, created_at, payload) "
                "VALUES (?, ?, ?, ?)",
                (alert.alert_id, alert.sme_id, alert.created_at, alert.model_dump_json()),
            )
        return alert

    def alerts(self, sme_id: str) -> list[WorkspaceAlert]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM workspace_alerts WHERE sme_id = ? "
                "ORDER BY created_at DESC, alert_id LIMIT 40",
                (sme_id,),
            ).fetchall()
        return [
            WorkspaceAlert.model_validate_json(row["payload"]).model_copy(
                update={
                    "resolved_at": row["resolved_at"],
                    "resolved_by": row["resolved_by"],
                }
            )
            for row in rows
        ]

    def unresolved_counts(self, sme_ids: list[str]) -> dict[str, int]:
        if not sme_ids:
            return {}
        parameters = ", ".join("?" for _ in sme_ids)
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT sme_id, COUNT(*) AS total FROM workspace_alerts "
                f"WHERE sme_id IN ({parameters}) AND resolved_at IS NULL GROUP BY sme_id",
                tuple(sme_ids),
            ).fetchall()
        return {row["sme_id"]: int(row["total"]) for row in rows}

    def acknowledge(self, sme_id: str, alert_id: str, actor: str) -> WorkspaceAlert | None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE workspace_alerts SET resolved_at = ?, resolved_by = ? "
                "WHERE sme_id = ? AND alert_id = ? AND resolved_at IS NULL",
                (datetime.now(UTC).isoformat(), actor, sme_id, alert_id),
            )
            row = conn.execute(
                "SELECT * FROM workspace_alerts WHERE sme_id = ? AND alert_id = ?",
                (sme_id, alert_id),
            ).fetchone()
        return (
            WorkspaceAlert.model_validate_json(row["payload"]).model_copy(
                update={
                    "resolved_at": row["resolved_at"],
                    "resolved_by": row["resolved_by"],
                }
            )
            if row
            else None
        )


def current_snapshot(analysis: CaseCashflowAnalysis) -> ReviewSnapshot:
    option = analysis.top_option
    scenario = analysis.scenario
    return ReviewSnapshot(
        decision=analysis.decision,
        funding_need_vnd=analysis.forecast.funding_need_26w_vnd,
        safety_buffer_vnd=analysis.forecast.safety_buffer_vnd,
        product_id=option.ma_san_pham if option else None,
        amount_vnd=option.amount_vnd if option else None,
        estimated_cost_vnd=option.estimated_cost_vnd if option else None,
        payoff_date=option.payoff_date if option else None,
        ready=option.ready if option else None,
        invoice_id=scenario.invoice_id if scenario else None,
        delay_days=scenario.delay_days if scenario else None,
        original_collection_date=scenario.original_date if scenario else None,
        revised_collection_date=scenario.revised_date if scenario else None,
        non_credit_actions=analysis.non_credit_actions,
        missing_documents=analysis.missing_credit_docs,
    )


def latest_publication(
    sessions: list[ReviewSessionOut],
) -> tuple[ReviewSessionOut, int] | None:
    items = [
        (entry.created_at, session.session_id, session, entry.revision_no)
        for session in sessions
        for entry in session.audit_trail
        if entry.action == "publish"
    ]
    if not items:
        return None
    _, _, session, revision_no = max(items, key=lambda item: item[:2])
    return session, revision_no


def monitor(
    engine: CashflowAnalysisEngine,
    sme_id: str,
    event: MonitoringEvent,
    actor: str,
    sessions: list[ReviewSessionOut],
) -> WorkspaceAlert:
    alert = WorkspaceAlert(
        alert_id=f"AL-{uuid4().hex}",
        sme_id=sme_id,
        actor=actor,
        created_at=datetime.now(UTC).isoformat(),
        event=event,
        severity="critical",
        explanation="Quyền truy cập đã được thu hồi.",
    )
    if event.kind == "consent_revoked":
        return alert

    publication = latest_publication(sessions)
    plan: OptimizeRequest | None = None
    previous_scenario = None
    if publication:
        session, revision_no = publication
        alert.baseline_session = session.session_id
        alert.baseline_revision = revision_no
        alert.before = next(r.snapshot for r in session.revisions if r.revision_no == revision_no)
        plan = alert.before.non_credit
        if alert.before.invoice_id and alert.before.delay_days:
            previous_scenario = (alert.before.invoice_id, alert.before.delay_days)
    else:
        alert.before = current_snapshot(engine.analyze(sme_id))

    if event.kind == "invoice_delayed":
        if not event.invoice_id or not event.delay_days:
            raise ValueError("Chọn hóa đơn và số ngày thu chậm.")
        result = engine.analyze(
            sme_id, scenario=(event.invoice_id, event.delay_days), non_credit=plan
        )
    else:
        shock = FinancialShock.model_validate(event.model_dump())
        result = engine.analyze(sme_id, scenario=previous_scenario, non_credit=plan, shock=shock)
    alert.after = current_snapshot(result)
    before, after = alert.before, alert.after
    if before.funding_need_vnd is not None and after.funding_need_vnd is not None:
        alert.funding_delta_vnd = after.funding_need_vnd - before.funding_need_vnd
    if before.estimated_cost_vnd is not None and after.estimated_cost_vnd is not None:
        alert.cost_delta_vnd = after.estimated_cost_vnd - before.estimated_cost_vnd
    still_eligible = next(
        (o for o in result.ranked_options if o.ma_san_pham == before.product_id), None
    )
    if before.ready and before.amount_vnd is not None and after.funding_need_vnd is not None:
        old_shortfall = max(0, (before.funding_need_vnd or 0) - before.amount_vnd)
        new_shortfall = max(0, after.funding_need_vnd - before.amount_vnd)
        if new_shortfall > old_shortfall:
            alert.prior_amount_shortfall_vnd = new_shortfall
    if alert.prior_amount_shortfall_vnd is not None:
        alert.severity = "critical"
        alert.explanation = "Số tiền theo phương án cũ không còn đáp ứng nhu cầu vốn."
    elif before.product_id and still_eligible is None:
        alert.severity, alert.explanation = "high", "Phương án cũ không còn đạt điều kiện."
    elif before.ready and still_eligible and (not still_eligible.ready or after.product_id is None):
        alert.severity, alert.explanation = (
            "critical",
            "Phương án cũ cần kiểm tra lại nguồn trả nợ.",
        )
    elif before.product_id != after.product_id or (
        abs(alert.funding_delta_vnd or 0) >= max(1_000_000, (before.funding_need_vnd or 0) // 20)
        or abs(alert.cost_delta_vnd or 0) >= max(1_000_000, (before.estimated_cost_vnd or 0) // 20)
    ):
        alert.severity, alert.explanation = (
            "medium",
            "Có thay đổi về nhu cầu vốn, chi phí hoặc lựa chọn ưu tiên.",
        )
    elif before.missing_documents != after.missing_documents:
        alert.severity, alert.explanation = "low", "Danh sách chứng từ cần bổ sung đã thay đổi."
    else:
        alert.severity, alert.explanation = "low", "Đã đối chiếu, chưa thấy thay đổi trọng yếu."
    return alert


def published_handover_facts(
    session: ReviewSessionOut, revision_no: int, baseline_need: int
) -> list[HandoverFact]:
    snapshot = next(r.snapshot for r in session.revisions if r.revision_no == revision_no)
    reference = f"{session.session_id}@{revision_no}"
    text = [f"Bản tư vấn đã gửi gần nhất là phiên bản {revision_no}."]
    if snapshot.funding_need_vnd is not None:
        delta = snapshot.funding_need_vnd - baseline_need
        text.append(
            f"Nhu cầu vốn theo bản đã chốt: {snapshot.funding_need_vnd:,} đ "
            f"(chênh {delta:+,} đ so với dữ liệu gốc)."
        )
    if snapshot.amount_vnd is not None:
        text.append(f"Số tiền tài trợ đã chốt: {snapshot.amount_vnd:,} đ.")
    if snapshot.estimated_cost_vnd is not None:
        text.append(f"Chi phí ước tính theo bản đã chốt: {snapshot.estimated_cost_vnd:,} đ.")
    if snapshot.invoice_id and snapshot.delay_days:
        text.append(
            f"Kịch bản đã chốt: hóa đơn {snapshot.invoice_id} thu chậm {snapshot.delay_days} ngày."
        )
    if snapshot.non_credit and snapshot.non_credit_actions:
        text.extend(
            f"Giả định phi tín dụng đã chốt: {action}" for action in snapshot.non_credit_actions
        )
    return [HandoverFact(source="history", reference=reference, text=item) for item in text]


def prioritize_handover(
    facts: list[HandoverFact],
    mode: HandoverMode,
    *,
    sme_id: str,
    traces: ScenarioTraceStore,
    client: LLMClient,
) -> HandoverOut:
    if not facts or not client.is_configured:
        return HandoverOut(mode=mode, facts=facts, llm_used=False)

    # Send only source categories and indices. The provider never receives amounts,
    # SME/record IDs, document names, notes, or conversation text.
    started = time.monotonic()
    ordered = facts
    accepted = False
    try:
        output = client.complete_json(
            [
                {
                    "role": "system",
                    "content": (
                        "Order the supplied evidence indices for an RM case briefing. "
                        'Return {"order":[indices]}. Include every index once. '
                        "Alerts first for changes/pending; analysis first for summary; "
                        "for handover, place actionable alerts before audited milestones."
                    ),
                },
                {
                    "role": "user",
                    "content": f"{mode}: "
                    + ", ".join(f"{index}={fact.source}" for index, fact in enumerate(facts)),
                },
            ]
        )
        order = output.get("order")
        if (
            not isinstance(order, list)
            or any(type(i) is not int for i in order)
            or sorted(order) != list(range(len(facts)))
        ):
            raise ValueError("Unexpected fact order")
        ordered = [facts[index] for index in order]
        accepted = True
    except ValueError:
        pass
    traces.record(
        sme_id=sme_id,
        question=f"Case handover ({mode})",
        mode="llm" if accepted else "error_fallback",
        status="success" if accepted else "fallback_success",
        model_name=client.model_name,
        action="case_handover",
        latency_ms=int((time.monotonic() - started) * 1000),
        model_usage=client.last_usage,
    )
    return HandoverOut(mode=mode, facts=ordered, llm_used=accepted)
