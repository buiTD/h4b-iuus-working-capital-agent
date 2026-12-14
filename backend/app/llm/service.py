"""Advisory orchestration: route RM questions through guardrails to the engine."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.cashflow.engine import CashflowAnalysisEngine
from app.cashflow.models import CaseCashflowAnalysis
from app.config import NON_APPROVAL_DISCLAIMER
from app.diagnosis.root_cause import DiagnosisEngine
from app.llm import fallback
from app.llm.client import (
    LLMCallError,
    LLMClient,
    LLMInvalidOutputError,
    LLMNotConfiguredError,
    LLMTimeoutError,
)
from app.llm.guardrails import (
    mark_untrusted,
    mask_pii_for_prompt,
    sanitize_output,
    validate_scenario_payload,
)
from app.llm.models import (
    AdvisoryChatResponse,
    ManualFallbackOption,
    ScenarioTraceOut,
    SuggestedScenario,
)
from app.llm.prompts import FEW_SHOT_EXAMPLES, SYSTEM_PROMPT
from app.llm.trace_store import ScenarioTraceStore
from app.stress.orchestrator import StressTestOrchestrator

logger = logging.getLogger("h4b_wc_agent.llm")

TraceMode = Literal["llm", "fallback", "timeout_fallback", "error_fallback", "rejected"]
TraceStatus = Literal[
    "success",
    "timeout",
    "invalid_output",
    "validation_error",
    "fallback_success",
]


@dataclass
class _ParseOutcome:
    parsed: dict[str, Any]
    llm_used: bool
    mode: TraceMode
    status: TraceStatus
    timed_out: bool = False
    error_detail: str | None = None


class AdvisoryService:
    """LLM-orchestrated (or deterministic fallback) advisory chat for the RM."""

    def __init__(
        self,
        db_path: Path,
        llm_client: LLMClient | None = None,
        trace_store: ScenarioTraceStore | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._engine = CashflowAnalysisEngine(db_path)
        self._diagnosis = DiagnosisEngine(db_path)
        self._stress = StressTestOrchestrator(db_path)
        self._llm = llm_client if llm_client is not None else LLMClient()
        self._trace_store = trace_store

    def suggest_scenarios(self, sme_id: str) -> list[SuggestedScenario]:
        """Return deterministic 1-click stress scenario suggestions for sme_id."""
        analysis = self._engine.analyze(sme_id.strip())
        return fallback.build_suggested_scenarios(analysis)

    def list_traces(self, sme_id: str, limit: int = 20) -> list[ScenarioTraceOut]:
        """Return persisted AI scenario traces strictly scoped to sme_id."""
        if self._trace_store is None:
            return []
        return self._trace_store.list_for_sme(sme_id.strip(), limit=limit)

    def chat(self, sme_id: str, message: str) -> AdvisoryChatResponse:
        """Parse the RM question, run the matching engine tool, narrate & trace."""
        t0 = time.perf_counter()
        normalized = sme_id.strip()
        analysis = self._engine.analyze(normalized)
        candidate_ids = [c.record_id for c in analysis.stress_candidates]
        preferred_id = fallback.pick_preferred_candidate_id(analysis)
        masked_message = mask_pii_for_prompt(message)

        outcome = self._parse_question(masked_message, analysis, preferred_id)
        action = str(outcome.parsed.get("action") or "unknown")
        manual_fallback = (
            self._build_manual_fallback(normalized, preferred_id, candidate_ids, outcome)
            if outcome.timed_out or outcome.mode == "error_fallback"
            else None
        )

        reply: str
        stress_result = None
        diagnosis = None
        parsed_invoice_id: str | None = None
        parsed_delay_days: int | None = None

        if action == "stress_test":
            try:
                parsed_invoice_id, parsed_delay_days = validate_scenario_payload(
                    outcome.parsed, set(candidate_ids)
                )
            except ValueError as exc:
                self._record_trace(
                    sme_id=normalized,
                    question=masked_message,
                    mode="rejected",
                    status="validation_error",
                    action="stress_test",
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    parsed_invoice_id=str(outcome.parsed.get("invoice_id") or "") or None,
                    parsed_delay_days=_safe_int(outcome.parsed.get("delay_days")),
                    error_detail=str(exc),
                )
                raise
            stress_result = self._stress.run(normalized, parsed_invoice_id, parsed_delay_days)
            reply = fallback.narrate_stress_result(stress_result)
        elif action == "explain":
            reply = fallback.narrate_analysis(analysis)
        elif action == "optimize":
            diagnosis = self._diagnosis.diagnose(normalized)
            reply = fallback.narrate_diagnosis(diagnosis)
        else:
            action = "unknown"
            reply = (
                "Tôi chưa hiểu yêu cầu. Bạn có thể hỏi: stress-test một hóa đơn "
                "('nếu hóa đơn X chậm N ngày'), giải thích nguyên nhân thiếu tiền, "
                "hoặc cách giảm nhu cầu vay bằng phương án phi tín dụng."
            )

        if outcome.timed_out and manual_fallback is not None:
            reply = (
                f"[Cảnh báo: AI vượt thời gian chờ ({self._llm.timeout_seconds:.0f}s), "
                "đã chuyển sang chế độ phân tích tất định / thao tác tay]\n"
                f"{reply}"
            )

        trace = self._record_trace(
            sme_id=normalized,
            question=masked_message,
            mode=outcome.mode,
            status=outcome.status,
            action=action,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            parsed_invoice_id=parsed_invoice_id,
            parsed_delay_days=parsed_delay_days,
            repayment_broken=stress_result.repayment_broken if stress_result else None,
            risk_increased=stress_result.risk_increased if stress_result else None,
            error_detail=outcome.error_detail,
        )

        return AdvisoryChatResponse(
            sme_id=normalized,
            action=action,
            reply=sanitize_output(reply, NON_APPROVAL_DISCLAIMER),
            llm_used=outcome.llm_used,
            trace_id=trace.trace_id if trace else None,
            trace_mode=outcome.mode,
            trace_status=outcome.status,
            timed_out=outcome.timed_out,
            manual_fallback=manual_fallback,
            stress_result=stress_result,
            diagnosis=diagnosis,
        )

    def _parse_question(
        self,
        masked_message: str,
        analysis: CaseCashflowAnalysis,
        preferred_id: str | None,
    ) -> _ParseOutcome:
        """Parse via LLM when configured; fall back deterministically with typed trace status."""
        candidate_ids = [c.record_id for c in analysis.stress_candidates]
        if not self._llm.is_configured:
            return _ParseOutcome(
                parsed=fallback.parse_rm_question(
                    masked_message, candidate_ids, preferred_invoice_id=preferred_id
                ),
                llm_used=False,
                mode="fallback",
                status="fallback_success",
            )

        context = self._build_untrusted_context(analysis)
        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for shot in FEW_SHOT_EXAMPLES:
            messages.append({"role": "user", "content": shot["user"]})
            messages.append({"role": "assistant", "content": shot["assistant"]})
        messages.append(
            {"role": "user", "content": f"CONTEXT:\n{context}\n\nCÂU HỎI RM: {masked_message}"}
        )

        try:
            parsed = self._llm.complete_json(messages)
            action = str(parsed.get("action") or "unknown")
            if action == "stress_test":
                validate_scenario_payload(parsed, set(candidate_ids))
            return _ParseOutcome(
                parsed=parsed,
                llm_used=True,
                mode="llm",
                status="success",
            )
        except LLMTimeoutError as exc:
            logger.warning("LLM timeout; falling back with manual option: %s", exc)
            return _ParseOutcome(
                parsed=fallback.parse_rm_question(
                    masked_message, candidate_ids, preferred_invoice_id=preferred_id
                ),
                llm_used=False,
                mode="timeout_fallback",
                status="timeout",
                timed_out=True,
                error_detail=str(exc),
            )
        except LLMNotConfiguredError as exc:
            logger.info("LLM not configured at call time: %s", exc)
            return _ParseOutcome(
                parsed=fallback.parse_rm_question(
                    masked_message, candidate_ids, preferred_invoice_id=preferred_id
                ),
                llm_used=False,
                mode="fallback",
                status="fallback_success",
                error_detail=str(exc),
            )
        except (LLMInvalidOutputError, LLMCallError, ValueError) as exc:
            logger.warning("LLM parse failed, using fallback parser: %s", exc)
            status_val: TraceStatus = (
                "invalid_output" if isinstance(exc, LLMInvalidOutputError) else "validation_error"
            )
            return _ParseOutcome(
                parsed=fallback.parse_rm_question(
                    masked_message, candidate_ids, preferred_invoice_id=preferred_id
                ),
                llm_used=False,
                mode="error_fallback",
                status=status_val,
                error_detail=str(exc),
            )

    @staticmethod
    def _build_untrusted_context(analysis: CaseCashflowAnalysis) -> str:
        repay_ids = (
            {s.record_id for s in analysis.top_option.repayment_sources}
            if analysis.top_option
            else set()
        )
        candidates_payload = [
            {
                "record_id": cand.record_id,
                "kind": cand.kind,
                "expected_date": cand.expected_date,
                "amount_vnd": cand.amount_vnd,
                "in_primary_repayment_sources": cand.record_id in repay_ids,
            }
            for cand in analysis.stress_candidates
        ]
        raw = (
            "Danh sách ứng viên stress-test: "
            + json.dumps(candidates_payload, ensure_ascii=False)
            + "\nTóm tắt phân tích:\n"
            + fallback.narrate_analysis(analysis)
        )
        return mark_untrusted(mask_pii_for_prompt(raw))

    def _build_manual_fallback(
        self,
        sme_id: str,
        preferred_id: str | None,
        candidate_ids: list[str],
        outcome: _ParseOutcome,
    ) -> ManualFallbackOption:
        reason = (
            f"AI vượt quá thời gian chờ {self._llm.timeout_seconds:.0f}s."
            if outcome.timed_out
            else f"AI trả kết quả không hợp lệ ({outcome.error_detail or 'error'})."
        )
        return ManualFallbackOption(
            reason=f"{reason} RM có thể chạy kịch bản stress-test thủ công bằng nút hoặc endpoint.",
            endpoint=f"/api/v1/stress-test/{sme_id}",
            suggested_invoice_id=preferred_id or (candidate_ids[0] if candidate_ids else None),
            suggested_delay_days=14,
            candidate_invoice_ids=candidate_ids[:5],
        )

    def _record_trace(
        self,
        *,
        sme_id: str,
        question: str,
        mode: TraceMode,
        status: TraceStatus,
        action: str,
        latency_ms: int,
        parsed_invoice_id: str | None = None,
        parsed_delay_days: int | None = None,
        repayment_broken: bool | None = None,
        risk_increased: bool | None = None,
        error_detail: str | None = None,
    ) -> ScenarioTraceOut | None:
        if self._trace_store is None:
            return None
        model_label = self._llm.model_name if self._llm.is_configured else "deterministic"
        return self._trace_store.record(
            sme_id=sme_id,
            question=question,
            mode=mode,
            status=status,
            model_name=model_label,
            action=action,
            latency_ms=latency_ms,
            parsed_invoice_id=parsed_invoice_id,
            parsed_delay_days=parsed_delay_days,
            repayment_broken=repayment_broken,
            risk_increased=risk_increased,
            error_detail=error_detail,
        )


def _safe_int(raw: Any) -> int | None:
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None
