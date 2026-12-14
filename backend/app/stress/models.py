"""Typed models for repayment-source stress-test orchestration."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.cashflow.models import CaseCashflowAnalysis, ProductOptionEvaluation, ScenarioResult
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER


class StressTestRequest(BaseModel):
    """Manual stress scenario: one invoice delayed by 1-28 days."""

    invoice_id: str
    delay_days: int = Field(ge=1, le=28)


class AdjustmentSuggestion(BaseModel):
    """Automatic recommendation adjustment when the stress scenario breaks repayment."""

    action: Literal[
        "giu_nguyen",
        "giam_so_tien_vay",
        "rut_ngan_ky_han",
        "yeu_cau_dat_coc",
        "khong_nen_vay",
    ]
    detail: str
    suggested_amount_vnd: int | None = None
    suggested_product: str | None = None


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
    adjustments: list[AdjustmentSuggestion] = Field(default_factory=list)
    stressed_analysis: CaseCashflowAnalysis
