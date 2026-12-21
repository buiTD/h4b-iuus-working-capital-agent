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


class OptimizeLeverRequest(BaseModel):
    """One selected non-credit lever and its assumptions."""

    lever: Literal["thu_som_cong_no", "dan_no_ncc", "von_chu"]
    invoice_ids: list[str] = Field(default_factory=list)
    discount_pct: float = Field(default=0.02, ge=0.0, le=0.2)
    bill_ids: list[str] = Field(default_factory=list)
    extra_days: int = Field(default=14, ge=1, le=90)
    amount_vnd: int = Field(default=0, ge=0)


class OptimizeRequest(BaseModel):
    levers: list[OptimizeLeverRequest] = Field(min_length=1)


class DeferredPayable(BaseModel):
    bill_id: str
    amount_vnd: int
    revised_due_date: str


class ForecastEvidence(BaseModel):
    monthly_operating_expense_vnd: int
    buffer_days: int
    buffer_floor_vnd: int
    buffer_rounding_vnd: int
    funding_rounding_vnd: int


class FinancialShock(BaseModel):
    """One hypothetical update applied to a working copy of the case inputs."""

    kind: Literal[
        "payment_received",
        "unexpected_expense",
        "revenue_decline",
        "credit_changed",
        "document_expired",
    ]
    invoice_id: str | None = Field(default=None, max_length=64)
    amount_vnd: int | None = Field(default=None, ge=1, le=100_000_000_000)
    week: int = Field(default=1, ge=1, le=26)
    percent: int | None = Field(default=None, ge=1, le=100)
    credit_group: int | None = Field(default=None, ge=1, le=5)
    document_code: str | None = Field(default=None, max_length=40)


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
    buffer_breach_weeks: list[int] = Field(default_factory=list)
    recovers_above_buffer_after_13w: bool = False
    decision_branch: DecisionBranch | None = None
    calculation: ForecastEvidence | None = None
    provenance: Provenance


class DecisionBranch(BaseModel):
    """BR-02 / Section 8.2: 13-week vs weeks 14-26 decision-matrix classification."""

    branch: Literal["1", "2", "3", "4a", "4b"]
    name: str
    condition: str
    action: str
    tenor_guidance: str
    tenor_band_days: tuple[int, int] | None = None
    monitoring_only: bool = False
    subgroup: Literal["", "recover_slowly", "dip_deeper"] = ""


class StructuralGate(BaseModel):
    """Section 8.2: unified structural-loss gate with EBITDA cross-check."""

    margin_condition_met: bool
    need_exceeds_opex: bool
    gate_met: bool
    ebitda_negative_months: int
    ebitda_corroborates: bool
    conflict: bool
    rm_review_required: bool
    note: str = ""


class ChecklistItem(BaseModel):
    """BR-11: one credit-file item split by retrieval responsibility."""

    ma_ho_so: str
    ten_ho_so: str
    trang_thai: str
    source: Literal["bank_retrieved", "customer_supplied", "unknown"]
    missing: bool


class DataControlSummary(BaseModel):
    """Section 8.6: per-case Data Contract control evidence."""

    usd_accounts_excluded: int = 0
    vnd_accounts_reconciled: int = 0
    vnd_accounts_unreconciled: list[str] = Field(default_factory=list)
    rut_von_chu_entries: int = 0
    rut_von_chu_total_vnd: int = 0
    missing_critical_payment_date: bool = False
    missing_harvest_date: bool = False
    overdue_ar_count: int = 0
    overdue_ap_count: int = 0


class RepaymentSource(BaseModel):
    """Specific receivable or sales order used to repay principal and interest."""

    record_id: str
    kind: Literal["accounts_receivable", "sales_orders"]
    expected_date: str
    amount_vnd: int


CoverageBand = Literal["shortlist", "partial", "insufficient", "none"]


class VPBankConditions(BaseModel):
    """Comparable cost ceiling and the deadline window in a what-if comparison."""

    cost_reduction_to_rank_first_vnd: int | None = None
    target_cost_vnd: int | None = None
    deadline_from: str | None = None
    deadline_through: str | None = None
    blockers: list[str] = Field(default_factory=list)


class ScreeningCounts(BaseModel):
    products_in_scope: int
    appendix_a_passed: int
    sizing_passed: int | None
    repayment_ready: int


class PricingEvidence(BaseModel):
    calculation_days: int
    interest_rate_annual: float
    fee_rate: float
    interest_vnd: int
    fee_vnd: int
    uses_estimated_days: bool = False


class ScoreComponent(BaseModel):
    metric: Literal["coverage", "cost", "speed", "tenor"]
    weight_percent: int
    points: float


class ScoreEvidence(BaseModel):
    total: int
    components: list[ScoreComponent]
    tenor_penalty_points: int = 0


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
    pricing_evidence: PricingEvidence | None = None
    payoff_date: str | None = None
    repayment_basis: Literal["cashflow_recovery", "named_receipts"] | None = None
    repayment_sources: list[RepaymentSource] = Field(default_factory=list)
    ready: bool = False
    score: int = 0
    score_evidence: ScoreEvidence | None = None
    reason_gap: str = ""
    improvement_conditions: VPBankConditions | None = None
    risk_note: str
    coverage_band: CoverageBand = "none"
    beyond_catalogue_tenor: bool = False
    buffer_breach_after_payoff: bool = False
    buffer_recovers_by_week26: bool = True


class ScenarioResult(BaseModel):
    """Metadata describing an applied invoice-delay stress scenario."""

    invoice_id: str
    delay_days: int
    original_date: str
    revised_date: str
    base_lowest_balance_vnd: int
    base_funding_need_vnd: int
    horizon_exceeded: bool = False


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
    screening_counts: ScreeningCounts | None = None
    non_credit: OptimizeRequest | None = None
    non_credit_actions: list[str] = Field(default_factory=list)
    deferred_payables: list[DeferredPayable] = Field(default_factory=list)
    missing_credit_docs: list[str]
    stress_candidates: list[RepaymentSource]
    scenario: ScenarioResult | None = None
    decision_branch: DecisionBranch | None = None
    structural_gate: StructuralGate | None = None
    data_controls: DataControlSummary | None = None
    checklist: list[ChecklistItem] = Field(default_factory=list)
    disclaimer: str = NON_APPROVAL_DISCLAIMER
