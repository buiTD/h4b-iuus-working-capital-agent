"""Typed domain and output models for cash-flow forecasting and option evaluation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.config import NON_APPROVAL_DISCLAIMER
from app.mocks.models import Provenance


class WeeklyBalance(BaseModel):
    """Computed Reference Cash Position B(k) for a single forecast week."""

    week: int
    start: str
    end: str
    inflow_vnd: int
    outflow_vnd: int
    balance_vnd: int


class CashflowForecast(BaseModel):
    """26-week Reference Cash Position output separating factual deficit and buffer."""

    sme_id: str
    opening_balance_vnd: int
    weeks: list[WeeklyBalance]
    lowest_balance_vnd: int
    lowest_week: int
    first_negative_week: int | None
    negative_week_gaps: list[list[int]]
    safety_buffer_vnd: int
    factual_deficit_vnd: int
    funding_need_13w_vnd: int
    funding_need_26w_vnd: int
    provenance: Provenance


class RepaymentSource(BaseModel):
    """Specific receivable or sales order used to repay principal and interest."""

    record_id: str
    kind: Literal["accounts_receivable", "sales_orders"]
    expected_date: str
    amount_vnd: int


class ProductOptionEvaluation(BaseModel):
    """Sizing, timing, pricing, and post-payoff feasibility for a single product."""

    ma_san_pham: str
    nha_cung_cap: str
    ten_san_pham: str
    nhom: str
    co_so_lai_suat: str
    eligible: bool
    first_rule_id: str | None = None
    first_reason: str
    amount_vnd: int = 0
    residual_deficit_vnd: int = 0
    coverage_ratio: float = 0.0
    earliest_disbursement_date: str | None = None
    draw_date: str | None = None
    deadline_date: str | None = None
    timely: bool = False
    tenor_days: int = 0
    days_used: int | None = None
    annual_rate: float | None = None
    estimated_cost_vnd: int | None = None
    payoff_date: str | None = None
    repayment_sources: list[RepaymentSource] = Field(default_factory=list)
    ready: bool = False
    score: int = 0
    reason_gap: str = ""
    risk_note: str


class ScenarioResult(BaseModel):
    """Metadata describing an applied invoice-delay stress scenario."""

    invoice_id: str
    delay_days: int
    original_date: str
    revised_date: str
    base_lowest_balance_vnd: int
    base_funding_need_vnd: int


class CaseCashflowAnalysis(BaseModel):
    """End-to-end deterministic analysis output for RM review."""

    sme_id: str
    loai_hinh: str
    pham_vi_tu_van: str
    decision: str
    total_ar_vnd: int
    total_ap_vnd: int
    forecast: CashflowForecast
    gross_margin_delta_pct: float
    monthly_operating_shortfall_vnd: int
    negative_ebitda_months: int
    top_option: ProductOptionEvaluation | None
    ranked_options: list[ProductOptionEvaluation]
    ineligible_options: list[ProductOptionEvaluation]
    vpbank_alternative: ProductOptionEvaluation | None
    missing_credit_docs: list[str]
    stress_candidates: list[RepaymentSource]
    scenario: ScenarioResult | None = None
    disclaimer: str = NON_APPROVAL_DISCLAIMER
