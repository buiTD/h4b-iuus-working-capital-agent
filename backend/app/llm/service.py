"""Advisory orchestration: route RM questions through guardrails to the engine."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from opentelemetry import trace

from app.cashflow.models import CaseCashflowAnalysis
from app.config import NON_APPROVAL_DISCLAIMER
from app.diagnosis.models import OptimizeRequest
from app.formatting import fmt_vnd_short
from app.llm import fallback
from app.llm.client import (
    LLMCallError,
    LLMCapacityError,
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
from app.llm.knowledge import retrieve_policies
from app.llm.models import (
    AdvisoryChatResponse,
    AdvisoryPlan,
    AdvisoryScenarioContext,
    ClarificationInvoice,
    FallbackReason,
    ManualFallbackOption,
    ModelUsage,
    PolicyReference,
    ScenarioClarification,
    ScenarioTraceOut,
    SuggestedScenario,
)
from app.llm.prompts import FEW_SHOT_EXAMPLES, SYSTEM_PROMPT
from app.llm.tools import CaseTools
from app.llm.trace_store import ScenarioTraceStore

logger = logging.getLogger("h4b_wc_agent.llm")
tracer = trace.get_tracer(__name__)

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
    plan: AdvisoryPlan
    llm_used: bool
    mode: TraceMode
    status: TraceStatus
    timed_out: bool = False
    error_detail: str | None = None
    fallback_reason: FallbackReason | None = None


class AdvisoryService:
    """LLM-orchestrated (or deterministic fallback) advisory chat for the RM."""

    def __init__(
        self,
        db_path: Path,
        llm_client: LLMClient | None = None,
        trace_store: ScenarioTraceStore | None = None,
    ) -> None:
        self._db_path = Path(db_path)
        self._llm = llm_client if llm_client is not None else LLMClient()
        self._trace_store = trace_store

    def suggest_scenarios(self, sme_id: str) -> list[SuggestedScenario]:
        """Return deterministic 1-click stress scenario suggestions for sme_id."""
        analysis = CaseTools(self._db_path, sme_id).analyze()
        return fallback.build_suggested_scenarios(analysis)

    def list_traces(self, sme_id: str, limit: int = 20) -> list[ScenarioTraceOut]:
        """Return persisted AI scenario traces strictly scoped to sme_id."""
        if self._trace_store is None:
            return []
        return self._trace_store.list_for_sme(sme_id.strip(), limit=limit)

    @tracer.start_as_current_span(
        "advisory.chat", record_exception=False, set_status_on_exception=False
    )
    def chat(
        self,
        sme_id: str,
        message: str,
        context: AdvisoryScenarioContext | None = None,
        check_consent: Callable[[], None] | None = None,
        *,
        non_credit: OptimizeRequest | None = None,
    ) -> AdvisoryChatResponse:
        """Parse the RM question, run the matching engine tool, narrate & trace."""
        t0 = time.perf_counter()
        normalized = sme_id.strip()
        tools = CaseTools(self._db_path, normalized, check_consent)
        analysis = tools.analyze(non_credit)
        candidate_ids = [c.record_id for c in analysis.stress_candidates]
        if context and (context.sme_id != normalized or context.invoice_id not in candidate_ids):
            raise ValueError("Kịch bản trước đó không thuộc hồ sơ đang xem")
        masked_message = mask_pii_for_prompt(message)
        choices = fallback.NamedInvoiceChoices.from_analysis(analysis)
        named_ids = choices.for_question(masked_message)

        with tracer.start_as_current_span(
            "advisory.retrieve", record_exception=False, set_status_on_exception=False
        ) as retrieval:
            references = retrieve_policies(masked_message)
            retrieval.set_attribute("iuus.reference.count", len(references))
        outcome = self._parse_question(masked_message, analysis, choices, context, references)
        model_usage = self._llm.last_usage
        if model_usage is not None:
            model_usage = model_usage.model_copy(
                update={
                    "candidate_count": len(candidate_ids),
                    "policy_excerpt_count": len(references),
                    "includes_previous_scenario": context is not None,
                }
            )
        if check_consent is not None:
            check_consent()
        plan = outcome.plan
        action = plan.action
        manual_fallback = (
            self._build_manual_fallback(normalized, candidate_ids, outcome)
            if outcome.timed_out or outcome.mode == "error_fallback"
            else None
        )

        reply: str
        stress_result = None
        diagnosis = None
        optimization = None
        clarification = None
        tool_runs = ["cashflow_analysis", "policy_lookup", "classify_request"]
        parsed_invoice_id: str | None = None
        parsed_delay_days: int | None = None

        if action == "stress_test":
            try:
                parsed_invoice_id, parsed_delay_days = validate_scenario_payload(
                    plan.model_dump(), candidate_ids, sme_id=normalized
                )
            except ValueError as exc:
                self._record_trace(
                    sme_id=normalized,
                    question=masked_message,
                    mode="rejected",
                    status="validation_error",
                    action="stress_test",
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    parsed_delay_days=plan.delay_days,
                    error_detail=str(exc),
                    model_usage=model_usage,
                )
                raise
            stress_result = tools.stress(parsed_invoice_id, parsed_delay_days, baseline=analysis)
            tool_runs.append("stress_test")
            reply = fallback.narrate_stress_result(stress_result)
            if fallback.requests_root_cause(masked_message):
                diagnosis = tools.diagnose()
                tool_runs.append("diagnosis")
                reply += "\n\n" + fallback.narrate_diagnosis(diagnosis)
        elif action == "clarify":
            delay_days = plan.delay_days
            if delay_days is not None and not 1 <= delay_days <= 28:
                delay_days = None
            invoice_id = plan.invoice_id if plan.invoice_id in candidate_ids else None
            relevant_ids = list(named_ids) if named_ids else candidate_ids
            clarification = ScenarioClarification(
                candidate_invoice_ids=relevant_ids,
                invoice_id=invoice_id,
                delay_days=delay_days,
                invoice_choices=[
                    ClarificationInvoice(
                        invoice_id=choice.record_id,
                        amount_vnd=choice.amount_vnd,
                        expected_date=choice.expected_date,
                    )
                    for choice in analysis.stress_candidates
                    if choice.record_id in relevant_ids and invoice_id is None
                ],
            )
            if not candidate_ids:
                reply = "Hồ sơ chưa có hóa đơn khớp với dự báo. Vui lòng kiểm tra dữ liệu gốc."
            elif named_ids is not None and len(named_ids) > 1:
                instruction = (
                    f"để thử kịch bản chậm {delay_days} ngày"
                    if delay_days is not None
                    else "và nhập số ngày chậm từ 1 đến 28"
                )
                reply = (
                    f"Có {len(named_ids)} khoản thu khớp với mô tả. "
                    f"Bạn chọn một hóa đơn {instruction}."
                )
            elif named_ids == ():
                reply = "Chưa xác định được khoản thu theo mô tả. Bạn chọn hóa đơn muốn mô phỏng."
            elif invoice_id is None and delay_days is None:
                reply = "Bạn muốn thử khoản thu nào? Hãy chọn hóa đơn và số ngày chậm từ 1 đến 28."
            elif invoice_id is None:
                reply = f"Bạn muốn thử hóa đơn nào về chậm {delay_days} ngày?"
            else:
                reply = f"Hóa đơn {invoice_id} sẽ chậm bao nhiêu ngày, từ 1 đến 28?"
        elif action == "explain":
            diagnosis = tools.diagnose()
            tool_runs.append("diagnosis")
            reply = (
                fallback.narrate_analysis(analysis) + "\n\n" + fallback.narrate_diagnosis(diagnosis)
            )
        elif action == "optimize":
            lever = fallback.parse_optimization_lever(masked_message)
            if lever:
                optimization = tools.optimize(OptimizeRequest(levers=[lever]))
                tool_runs.append("non_credit_simulation")
                reply = (
                    "Với giả định này, nhu cầu vốn trong 26 tuần đổi từ "
                    f"{fmt_vnd_short(optimization.funding_need_before_26w_vnd)} thành "
                    f"{fmt_vnd_short(optimization.funding_need_after_26w_vnd)}. "
                    "Bạn cần xác nhận điều kiện với các bên trước khi áp dụng."
                )
                if optimization.payables_after_horizon:
                    reply += " Khoản chi dời ngoài 26 tuần vẫn phải thanh toán theo ngày mới."
            else:
                diagnosis = tools.diagnose()
                tool_runs.append("diagnosis")
                reply = (
                    f"{fallback.narrate_diagnosis(diagnosis)}\n"
                    "Để mô phỏng, nêu mã hóa đơn và mức chiết khấu khi thu sớm, "
                    "mã khoản phải trả và số ngày giãn nợ, hoặc số vốn chủ bổ sung theo triệu đồng."
                )
        elif references:
            action = "explain"
            reply = "Có thể đối chiếu câu hỏi với các quy tắc của hệ thống bên dưới."
        else:
            action = "unknown"
            reply = (
                "Bạn muốn tìm hiểu phần nào của hồ sơ? Bạn có thể hỏi:\n"
                "• Stress-test: 'Nếu hóa đơn lớn nhất về chậm 14 ngày thì sao?'\n"
                "• Giải thích: 'Vì sao doanh nghiệp cần vay?', 'Phương án nào phù hợp nhất?'\n"
                "• Phi tín dụng: 'Làm sao giảm nhu cầu vay?'"
            )

        if check_consent is not None:
            check_consent()
        span = trace.get_current_span()
        span.set_attribute("iuus.action", action)
        span.set_attribute("iuus.mode", outcome.mode)
        if outcome.fallback_reason:
            span.set_attribute("iuus.fallback.reason", outcome.fallback_reason)
        trace_record = self._record_trace(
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
            model_usage=model_usage,
        )

        return AdvisoryChatResponse(
            sme_id=normalized,
            action=action,
            reply=sanitize_output(reply, NON_APPROVAL_DISCLAIMER),
            llm_used=outcome.llm_used,
            fallback_reason=outcome.fallback_reason,
            trace_id=trace_record.trace_id if trace_record else None,
            trace_mode=outcome.mode,
            trace_status=outcome.status,
            model_usage=model_usage,
            timed_out=outcome.timed_out,
            manual_fallback=manual_fallback,
            stress_result=stress_result,
            diagnosis=diagnosis,
            optimization=optimization,
            clarification=clarification,
            tool_runs=tool_runs,
            references=references,
        )

    @tracer.start_as_current_span(
        "advisory.classify", record_exception=False, set_status_on_exception=False
    )
    def _parse_question(
        self,
        masked_message: str,
        analysis: CaseCashflowAnalysis,
        choices: fallback.NamedInvoiceChoices,
        previous: AdvisoryScenarioContext | None,
        references: list[PolicyReference],
    ) -> _ParseOutcome:
        """Parse via LLM when configured; fall back deterministically with typed trace status."""
        self._llm.last_usage = None
        candidate_ids = [c.record_id for c in analysis.stress_candidates]
        named_ids = choices.for_question(masked_message)
        local = AdvisoryPlan.model_validate(
            fallback.parse_rm_question(
                masked_message, candidate_ids, context=previous, named_ids=named_ids
            )
        )
        if local.action == "clarify" and named_ids is not None and len(named_ids) != 1:
            return _ParseOutcome(local, False, "fallback", "fallback_success")
        if not self._llm.is_configured:
            return _ParseOutcome(
                plan=local,
                llm_used=False,
                mode="fallback",
                status="fallback_success",
                fallback_reason="not_configured",
            )

        context = self._build_untrusted_context(analysis, choices, previous, references)
        messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for shot in FEW_SHOT_EXAMPLES:
            messages.append({"role": "user", "content": shot["user"]})
            messages.append({"role": "assistant", "content": shot["assistant"]})
        question_json = json.dumps({"question": masked_message}, ensure_ascii=False)
        messages.append({"role": "user", "content": f"CONTEXT:\n{context}\n\n{question_json}"})

        try:
            plan = AdvisoryPlan.model_validate(self._llm.complete_json(messages))
            if local.action in {"stress_test", "clarify", "optimize"}:
                if plan != local:
                    return _ParseOutcome(
                        local,
                        False,
                        "fallback",
                        "fallback_success",
                        error_detail="scenario_mismatch",
                        fallback_reason="scenario_mismatch",
                    )
            elif plan.action in {"stress_test", "clarify"}:
                # A model may identify the intent, but parameters must be grounded in the request.
                grounded = AdvisoryPlan.model_validate(
                    fallback.parse_rm_question(
                        f"stress {masked_message}",
                        candidate_ids,
                        context=previous,
                        named_ids=named_ids,
                    )
                )
                if plan != grounded:
                    return _ParseOutcome(
                        grounded,
                        False,
                        "fallback",
                        "fallback_success",
                        error_detail="scenario_mismatch",
                        fallback_reason="scenario_mismatch",
                    )
            return _ParseOutcome(
                plan=plan,
                llm_used=True,
                mode="llm",
                status="success",
            )
        except LLMTimeoutError:
            logger.warning("LLM timeout; falling back with manual option")
            return _ParseOutcome(
                plan=local,
                llm_used=False,
                mode="timeout_fallback",
                status="timeout",
                timed_out=True,
                error_detail="LLM timeout",
                fallback_reason="timeout",
            )
        except LLMNotConfiguredError:
            logger.info("LLM not configured at call time")
            return _ParseOutcome(
                plan=local,
                llm_used=False,
                mode="fallback",
                status="fallback_success",
                fallback_reason="not_configured",
            )
        except LLMCapacityError as exc:
            return _ParseOutcome(
                plan=local,
                llm_used=False,
                mode="error_fallback",
                status="fallback_success",
                error_detail=str(exc),
                fallback_reason="provider_error",
            )
        except (LLMInvalidOutputError, LLMCallError, ValueError) as exc:
            logger.warning("LLM parse failed, using fallback parser: %s", type(exc).__name__)
            status_val: TraceStatus = (
                "invalid_output" if isinstance(exc, LLMInvalidOutputError) else "validation_error"
            )
            return _ParseOutcome(
                plan=local,
                llm_used=False,
                mode="error_fallback",
                status=status_val,
                error_detail=type(exc).__name__,
                fallback_reason="provider_error"
                if isinstance(exc, LLMCallError)
                else "invalid_output",
            )

    @staticmethod
    def _build_untrusted_context(
        analysis: CaseCashflowAnalysis,
        choices: fallback.NamedInvoiceChoices,
        previous: AdvisoryScenarioContext | None,
        references: list[PolicyReference],
    ) -> str:
        candidates_payload = [
            {
                "record_id": cand.record_id,
                "kind": cand.kind,
                "expected_date": cand.expected_date,
                "amount_vnd": cand.amount_vnd,
                "in_primary_repayment_sources": cand.record_id in choices.primary,
            }
            for cand in analysis.stress_candidates
        ]
        raw = json.dumps(
            {
                "stress_candidates": candidates_payload,
                "largest_collection_id": choices.largest[0] if len(choices.largest) == 1 else None,
                "primary_repayment_id": choices.primary[0] if len(choices.primary) == 1 else None,
                "previous_scenario": previous.model_dump(exclude={"sme_id"}) if previous else None,
                "policy_references": [reference.model_dump() for reference in references],
            },
            ensure_ascii=False,
        )
        return mark_untrusted(mask_pii_for_prompt(raw))

    def _build_manual_fallback(
        self,
        sme_id: str,
        candidate_ids: list[str],
        outcome: _ParseOutcome,
    ) -> ManualFallbackOption:
        reasons = {
            "input_limit": "Yêu cầu đã vượt giới hạn dữ liệu gửi AI.",
            "local_quota": "Đã chạm hạn mức gọi AI của ứng dụng.",
            "budget_unavailable": "Chưa xác minh được hạn mức gọi AI.",
            "provider_402": "Dịch vụ AI báo hết số dư hoặc hạn mức thanh toán.",
            "provider_429": "Dịch vụ AI đang giới hạn số lượt gọi.",
            "provider_503": "Dịch vụ AI đang quá tải.",
        }
        if outcome.timed_out:
            reason = f"AI vượt quá thời gian chờ {self._llm.timeout_seconds:.0f}s."
        else:
            reason = reasons.get(outcome.error_detail or "", "Kết nối với mô hình AI bị gián đoạn.")
        return ManualFallbackOption(
            reason=reason,
            endpoint=f"/api/v1/stress-test/{sme_id}",
            suggested_invoice_id=outcome.plan.invoice_id
            if outcome.plan.invoice_id in candidate_ids
            else None,
            suggested_delay_days=outcome.plan.delay_days
            if outcome.plan.delay_days is not None and 1 <= outcome.plan.delay_days <= 28
            else 14,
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
        model_usage: ModelUsage | None = None,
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
            model_usage=model_usage,
        )
