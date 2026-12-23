"""SQLite-backed trace store for AI advisory and stress-scenario executions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from app.llm.models import CacheDashboard, ModelCacheSummary, ModelUsage, ScenarioTraceOut
from app.runtime_db import RuntimeStore
from app.security.pii import redact_text_for_log

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ai_scenario_traces (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT UNIQUE NOT NULL,
    sme_id TEXT NOT NULL,
    question_masked TEXT NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    model_name TEXT NOT NULL,
    action TEXT NOT NULL,
    parsed_invoice_id TEXT,
    parsed_delay_days INTEGER,
    repayment_broken INTEGER,
    risk_increased INTEGER,
    error_detail TEXT,
    latency_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_traces_sme_seq
    ON ai_scenario_traces (sme_id, seq DESC);
CREATE INDEX IF NOT EXISTS idx_ai_traces_created_at ON ai_scenario_traces (created_at DESC);
CREATE TABLE IF NOT EXISTS ai_model_usage (
    trace_id TEXT PRIMARY KEY REFERENCES ai_scenario_traces(trace_id),
    payload TEXT NOT NULL
);
"""


class ScenarioTraceStore:
    """Persist PII-safe AI scenario parsing, fallback, and timeout traces per SME."""

    def __init__(self, db_path: Path | str = ":memory:") -> None:
        self._db = RuntimeStore(db_path, SCHEMA_SQL, named_rows=True)

    def record(
        self,
        *,
        sme_id: str,
        question: str,
        mode: Literal["llm", "fallback", "timeout_fallback", "error_fallback", "rejected"],
        status: Literal[
            "success",
            "timeout",
            "invalid_output",
            "validation_error",
            "fallback_success",
        ],
        model_name: str,
        action: str,
        latency_ms: int,
        parsed_invoice_id: str | None = None,
        parsed_delay_days: int | None = None,
        repayment_broken: bool | None = None,
        risk_increased: bool | None = None,
        error_detail: str | None = None,
        model_usage: ModelUsage | None = None,
    ) -> ScenarioTraceOut:
        """Persist one trace row strictly scoped to sme_id with PII redacted."""
        normalized_sme = sme_id.strip()
        trace_id = f"TRC-{uuid.uuid4().hex[:10].upper()}"
        created_at = datetime.now(UTC).isoformat()
        safe_question = redact_text_for_log(question.strip())
        safe_error = redact_text_for_log(error_detail) or None
        safe_invoice_id = redact_text_for_log(parsed_invoice_id) or None
        broken_int = None if repayment_broken is None else int(repayment_broken)
        risk_int = None if risk_increased is None else int(risk_increased)
        with self._db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO ai_scenario_traces (
                    trace_id, sme_id, question_masked, mode, status, model_name,
                    action, parsed_invoice_id, parsed_delay_days, repayment_broken,
                    risk_increased, error_detail, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    normalized_sme,
                    safe_question,
                    mode,
                    status,
                    model_name or "deterministic",
                    action,
                    safe_invoice_id,
                    parsed_delay_days,
                    broken_int,
                    risk_int,
                    safe_error,
                    max(0, int(latency_ms)),
                    created_at,
                ),
            )
            if model_usage is not None:
                conn.execute(
                    "INSERT INTO ai_model_usage(trace_id, payload) VALUES (?, ?)",
                    (trace_id, model_usage.model_dump_json()),
                )
        return ScenarioTraceOut(
            trace_id=trace_id,
            sme_id=normalized_sme,
            question_masked=safe_question,
            mode=mode,
            status=status,
            model_name=model_name or "deterministic",
            action=action,
            parsed_invoice_id=safe_invoice_id,
            parsed_delay_days=parsed_delay_days,
            repayment_broken=repayment_broken,
            risk_increased=risk_increased,
            error_detail=safe_error,
            latency_ms=max(0, int(latency_ms)),
            created_at=created_at,
            model_usage=model_usage,
        )

    def list_for_sme(self, sme_id: str, limit: int = 20) -> list[ScenarioTraceOut]:
        """Return newest traces strictly matching sme_id."""
        normalized_sme = sme_id.strip()
        bounded = max(1, min(limit, 100))
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT ai_scenario_traces.trace_id, sme_id, question_masked, mode, status,
                       model_name, action, parsed_invoice_id, parsed_delay_days, repayment_broken,
                       risk_increased, error_detail, latency_ms, created_at,
                       ai_model_usage.payload AS model_usage
                FROM ai_scenario_traces
                LEFT JOIN ai_model_usage USING (trace_id)
                WHERE sme_id = ?
                ORDER BY seq DESC
                LIMIT ?
                """,
                (normalized_sme, bounded),
            ).fetchall()
        return [
            ScenarioTraceOut(
                trace_id=row["trace_id"],
                sme_id=row["sme_id"],
                question_masked=redact_text_for_log(row["question_masked"]),
                mode=row["mode"],
                status=row["status"],
                model_name=row["model_name"],
                action=row["action"],
                parsed_invoice_id=redact_text_for_log(row["parsed_invoice_id"]) or None,
                parsed_delay_days=row["parsed_delay_days"],
                repayment_broken=(
                    None if row["repayment_broken"] is None else bool(row["repayment_broken"])
                ),
                risk_increased=(
                    None if row["risk_increased"] is None else bool(row["risk_increased"])
                ),
                error_detail=redact_text_for_log(row["error_detail"]) or None,
                latency_ms=int(row["latency_ms"]),
                created_at=row["created_at"],
                model_usage=(
                    ModelUsage.model_validate_json(row["model_usage"])
                    if row["model_usage"]
                    else None
                ),
            )
            for row in rows
        ]

    def cache_dashboard(self) -> CacheDashboard:
        """Aggregate cache counters without reading case details or prompt contents."""
        window_minutes, limit = 60, 1000
        now = datetime.now(UTC)
        since = (now - timedelta(minutes=window_minutes)).isoformat()
        with self._db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT usage.payload
                FROM ai_scenario_traces AS trace
                JOIN ai_model_usage AS usage ON usage.trace_id = trace.trace_id
                WHERE trace.created_at >= ?
                ORDER BY trace.created_at DESC, trace.seq DESC
                LIMIT ?
                """,
                (since, limit + 1),
            ).fetchall()
        groups: dict[tuple[str, str], ModelCacheSummary] = {}
        for row in rows[:limit]:
            usage = ModelUsage.model_validate_json(row["payload"])
            key = (usage.provider, usage.model)
            if key not in groups:
                groups[key] = ModelCacheSummary(provider=usage.provider, model=usage.model)
            summary = groups[key]
            summary.observed_calls += 1
            total = usage.cache_total_input_tokens
            # Older Anthropic traces report only the uncached portion as input_tokens.
            if total is None and usage.provider != "anthropic":
                total = usage.input_tokens
            cached = usage.cached_input_tokens
            if total is None or cached is None or not 0 <= cached <= total or total == 0:
                continue
            summary.measured_calls += 1
            summary.hit_calls += int(cached > 0)
            summary.input_tokens += total
            summary.cached_input_tokens += cached
        return CacheDashboard(
            window_minutes=window_minutes,
            refreshed_at=now.isoformat(),
            sample_limited=len(rows) > limit,
            models=[groups[key] for key in sorted(groups)],
        )
