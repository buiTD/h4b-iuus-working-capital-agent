"""Typed models for repayment-source stress-test orchestration."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.cashflow.models import (
    CaseCashflowAnalysis,
    OptimizeRequest,
    ProductOptionEvaluation,
    ScenarioResult,
)
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.diagnosis.models import NonCreditLever

DEFAULT_DELAY_PRESETS: tuple[int, ...] = (7, 14, 28)
RepaymentStatus = Literal[
    "safe",
    "broken",
    "no_baseline_plan",
    "insufficient_evidence",
    "not_applicable",
]


class StressTestRequest(BaseModel):
    """Manual stress scenario: one invoice delayed by 1-28 days."""

    invoice_id: str
    delay_days: int = Field(ge=1, le=28)
    non_credit: OptimizeRequest | None = None


class AdjustmentSuggestion(BaseModel):
    """Automatic recommendation adjustment when the stress scenario breaks repayment."""

    action: Literal[
        "giu_nguyen",
        "giam_so_tien_vay",
        "rut_ngan_ky_han",
        "dieu_chinh_phuong_an",
        "doi_phuong_an",
        "yeu_cau_dat_coc",
        "khong_nen_vay",
    ]
    detail: str
    suggested_amount_vnd: int | None = None
    suggested_product: str | None = None


class StressComparison(BaseModel):
    """Before/after deterministic metrics comparing baseline vs stressed 26-week runs."""

    baseline_lowest_balance_vnd: int
    stressed_lowest_balance_vnd: int
    lowest_balance_delta_vnd: int
    baseline_lowest_week: int
    stressed_lowest_week: int
    baseline_first_negative_week: int | None
    stressed_first_negative_week: int | None
    baseline_funding_need_13w_vnd: int
    stressed_funding_need_13w_vnd: int
    funding_need_13w_delta_vnd: int
    baseline_funding_need_26w_vnd: int
    stressed_funding_need_26w_vnd: int
    funding_need_26w_delta_vnd: int
    baseline_top_product: str | None = None
    stressed_top_product: str | None = None
    baseline_top_amount_vnd: int | None = None
    stressed_top_amount_vnd: int | None = None
    baseline_repayment_total_vnd: int = 0
    stressed_repayment_total_vnd: int = 0
    repayment_total_delta_vnd: int = 0


class AffectedRepaymentSource(BaseModel):
    """Repayment source impacted by delaying an inflow invoice or order."""

    record_id: str
    kind: Literal["accounts_receivable", "sales_orders"]
    original_date: str
    revised_date: str | None = None
    amount_vnd: int
    impact: Literal["delayed", "dropped", "retained", "added"]
    detail: str


class RetestAttempt(BaseModel):
    product_id: str
    amount_vnd: int
    payoff_date: str | None = None
    feasible: bool
    reason: str
    repayment_source_ids: list[str] = Field(default_factory=list)


class RepaymentBreakdown(BaseModel):
    """End-of-week reconciliation with the loan layered over projected operating cash."""

    draw_date: str
    payoff_date: str
    week_end: str
    opening_balance_vnd: int
    inflow_vnd: int
    outflow_vnd: int
    principal_vnd: int
    cost_vnd: int
    before_payment_vnd: int
    after_payment_vnd: int
    lowest_after_payment_vnd: int
    safety_buffer_vnd: int
    funding_gap_vnd: int


class StressTestResponse(BaseModel):
    """Baseline vs stressed analysis with automatic adjustment suggestions."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    scenario: ScenarioResult
    baseline_decision: str
    stressed_decision: str
    baseline_top: ProductOptionEvaluation | None
    stressed_top: ProductOptionEvaluation | None
    repayment_broken: bool
    repayment_status: RepaymentStatus
    risk_increased: bool = False
    mapping_status: Literal["verified", "horizon_exceeded"] = "verified"
    comparison: StressComparison | None = None
    baseline_repayment: RepaymentBreakdown | None = None
    original_under_stress: RepaymentBreakdown | None = None
    recalculated_repayment: RepaymentBreakdown | None = None
    affected_repayment_sources: list[AffectedRepaymentSource] = Field(default_factory=list)
    non_credit_alternatives: list[NonCreditLever] = Field(default_factory=list)
    adjustments: list[AdjustmentSuggestion] = Field(default_factory=list)
    retest_attempts: list[RetestAttempt] = Field(default_factory=list)
    stressed_analysis: CaseCashflowAnalysis


class StressPresetResponse(BaseModel):
    """Section 8.4: default +7/+14/+28-day delay runs on the largest candidate."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    invoice_id: str
    presets: list[int] = Field(default_factory=lambda: list(DEFAULT_DELAY_PRESETS))
    results: list[StressTestResponse] = Field(default_factory=list)
