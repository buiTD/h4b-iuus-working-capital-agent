"""Typed models for the advisory chat endpoint, AI traces, and manual fallback."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.cashflow.models import OptimizeRequest
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.diagnosis.models import DiagnosisReport, OptimizeResponse
from app.stress.models import StressTestResponse

AdvisoryAction = Literal["stress_test", "clarify", "explain", "optimize", "unknown"]
FallbackReason = Literal[
    "not_configured", "timeout", "provider_error", "invalid_output", "scenario_mismatch"
]


class AdvisoryPlan(BaseModel):
    action: AdvisoryAction
    invoice_id: str | None = None
    delay_days: int | None = Field(default=None, strict=True)


class AdvisoryScenarioContext(BaseModel):
    """Previous scenario in the current case and client conversation."""

    sme_id: str = Field(min_length=1, max_length=32)
    invoice_id: str = Field(min_length=1, max_length=100)
    delay_days: int | None = Field(default=None, ge=1, le=28)


class AdvisoryChatRequest(BaseModel):
    """Free-text question from the RM."""

    message: str = Field(min_length=1, max_length=2000)
    context: AdvisoryScenarioContext | None = None
    non_credit: OptimizeRequest | None = None


class ClarificationInvoice(BaseModel):
    invoice_id: str
    amount_vnd: int
    expected_date: str


class ScenarioClarification(BaseModel):
    candidate_invoice_ids: list[str]
    invoice_id: str | None = None
    delay_days: int | None = None
    invoice_choices: list[ClarificationInvoice] = Field(default_factory=list)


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


class PolicyReference(BaseModel):
    """Reviewed system policy excerpt and its document source."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    excerpt: str
    source: str


class ModelUsage(BaseModel):
    """Metadata for one attempted model request, with no prompt or raw case data."""

    provider: str
    model: str
    prompt_bytes: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    output_limit_tokens: int | None = None
    cached_input_tokens: int | None = None
    cache_total_input_tokens: int | None = None
    candidate_count: int = 0
    policy_excerpt_count: int = 0
    includes_previous_scenario: bool = False


class ModelCacheSummary(BaseModel):
    provider: str
    model: str
    observed_calls: int = 0
    measured_calls: int = 0
    hit_calls: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0


class CacheDashboard(BaseModel):
    window_minutes: int
    refreshed_at: str
    sample_limited: bool
    models: list[ModelCacheSummary]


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
    model_usage: ModelUsage | None = None


class AdvisoryChatResponse(BaseModel):
    """Guardrailed advisory reply; all numbers come from the deterministic engine."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    action: AdvisoryAction
    reply: str
    llm_used: bool
    fallback_reason: FallbackReason | None = None
    trace_id: str | None = None
    trace_mode: str = "fallback"
    trace_status: str = "fallback_success"
    model_usage: ModelUsage | None = None
    timed_out: bool = False
    manual_fallback: ManualFallbackOption | None = None
    stress_result: StressTestResponse | None = None
    diagnosis: DiagnosisReport | None = None
    optimization: OptimizeResponse | None = None
    clarification: ScenarioClarification | None = None
    tool_runs: list[str] = Field(default_factory=list)
    references: list[PolicyReference] = Field(default_factory=list)
