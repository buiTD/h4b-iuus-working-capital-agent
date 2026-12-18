"""Typed output models for root-cause diagnosis and non-credit optimization."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.cashflow.models import CashflowForecast
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.diagnosis.pain_codes import PainCodeResult, PayrollUrgency
from app.mocks.models import Provenance


class DiagnosisFinding(BaseModel):
    """Single deterministic root-cause finding with traceable evidence."""

    code: str
    severity: Literal["info", "warning", "critical"]
    title: str
    detail: str
    amount_vnd: int = 0
    evidence: dict[str, Any] = Field(default_factory=dict)


class NonCreditLever(BaseModel):
    """A proposed non-credit lever (early collection, AP extension, owner capital)."""

    lever: Literal["thu_som_cong_no", "dan_no_ncc", "von_chu"]
    title: str
    description: str
    potential_amount_vnd: int
    params: dict[str, Any] = Field(default_factory=dict)


class DiagnosisReport(BaseModel):
    """Root-cause diagnosis report combining findings and non-credit levers."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    funding_need_13w_vnd: int
    funding_need_26w_vnd: int
    first_negative_week: int | None
    safety_buffer_vnd: int
    findings: list[DiagnosisFinding] = Field(default_factory=list)
    levers: list[NonCreditLever] = Field(default_factory=list)
    pain_codes: list[PainCodeResult] = Field(default_factory=list)
    payroll_urgency: PayrollUrgency | None = None
    anchor_buyers: int = 0
    provenance: Provenance


class OptimizeLeverRequest(BaseModel):
    """One selected non-credit lever with its parameters."""

    lever: Literal["thu_som_cong_no", "dan_no_ncc", "von_chu"]
    invoice_ids: list[str] = Field(default_factory=list)
    discount_pct: float = Field(default=0.02, ge=0.0, le=0.2)
    bill_ids: list[str] = Field(default_factory=list)
    extra_days: int = Field(default=14, ge=1, le=90)
    amount_vnd: int = Field(default=0, ge=0)


class OptimizeRequest(BaseModel):
    """Set of non-credit levers the RM/SME agrees to simulate."""

    levers: list[OptimizeLeverRequest] = Field(min_length=1)


class DeferredPayable(BaseModel):
    bill_id: str
    amount_vnd: int
    revised_due_date: str


class OptimizeResponse(BaseModel):
    """Funding need before/after applying the selected non-credit levers."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    funding_need_before_13w_vnd: int
    funding_need_before_26w_vnd: int
    funding_need_after_13w_vnd: int
    funding_need_after_26w_vnd: int
    reduction_vnd: int
    delta_vnd: int
    direction: Literal["increased", "decreased", "unchanged"]
    payables_after_horizon: list[DeferredPayable] = Field(default_factory=list)
    applied_levers: list[str] = Field(default_factory=list)
    forecast_after: CashflowForecast
    provenance: Provenance
