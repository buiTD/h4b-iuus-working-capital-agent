"""Typed models for the advisory chat endpoint, AI traces, and manual fallback."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.diagnosis.models import DiagnosisReport
from app.stress.models import StressTestResponse


class AdvisoryChatRequest(BaseModel):
    """Free-text question from the RM."""

    message: str = Field(min_length=1, max_length=2000)


class ManualFallbackOption(BaseModel):
    """Structured guidance allowing the RM to run stress-test manually on timeout/failure."""

    reason: str
    endpoint: str
    suggested_invoice_id: str | None = None
    suggested_delay_days: int = 14
    candidate_invoice_ids: list[str] = Field(default_factory=list)


class SuggestedScenario(BaseModel):
    """Deterministic 1-click scenario chip generated from the SME's top candidates."""

    label: str
    prompt: str
    invoice_id: str
    delay_days: int
    amount_vnd: int
    expected_date: str


class ScenarioTraceOut(BaseModel):
    """Persisted trace of an AI advisory / stress-scenario attempt (PII-masked)."""

    trace_id: str
    sme_id: str
    question_masked: str
    mode: Literal["llm", "fallback", "timeout_fallback", "error_fallback", "rejected"]
    status: Literal["success", "timeout", "invalid_output", "validation_error", "fallback_success"]
    model_name: str
    action: str
    parsed_invoice_id: str | None = None
    parsed_delay_days: int | None = None
    repayment_broken: bool | None = None
    risk_increased: bool | None = None
    error_detail: str | None = None
    latency_ms: int
    created_at: str


class AdvisoryChatResponse(BaseModel):
    """Guardrailed advisory reply; all numbers come from the deterministic engine."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    action: str
    reply: str
    llm_used: bool
    trace_id: str | None = None
    trace_mode: str = "fallback"
    trace_status: str = "fallback_success"
    timed_out: bool = False
    manual_fallback: ManualFallbackOption | None = None
    stress_result: StressTestResponse | None = None
    diagnosis: DiagnosisReport | None = None
