"""Typed models for the RM review & approval workflow."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.cashflow.models import OptimizeRequest, RepaymentSource
from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.mocks.models import Provenance

ReviewStatus = Literal["draft", "in_review", "returned", "approved", "published"]


class ReviewSessionCreate(BaseModel):
    """Create a review session by snapshotting the current engine analysis."""

    sme_id: str
    created_by: str = Field(min_length=1, max_length=100)
    invoice_id: str | None = None
    delay_days: int | None = Field(default=None, ge=1, le=28)
    non_credit: OptimizeRequest | None = None


class ReviewActionRequest(BaseModel):
    """Generic review action (submit / return)."""

    actor: str = Field(min_length=1, max_length=100)
    reason: str = ""


class ReviewConfirmations(BaseModel):
    """The RM attests to each required check on the displayed advisory revision."""

    funding_and_repayment: Literal[True]
    risks_and_documents: Literal[True]
    customer_summary: Literal[True]


class ReviewApproveRequest(ReviewActionRequest):
    revision_no: int = Field(ge=1, strict=True)
    confirmations: ReviewConfirmations


class ReviewPublishRequest(ReviewActionRequest):
    revision_no: int | None = Field(default=None, ge=1, strict=True)


class ReviewEditRequest(BaseModel):
    """RM edits the recommended amount/product; creates a new revision."""

    actor: str = Field(min_length=1, max_length=100)
    note: str = ""
    amount_vnd: int | None = Field(default=None, ge=0)
    ma_san_pham: str | None = None


class ReviewScenarioChangeRequest(BaseModel):
    """RM changes or resets the stress scenario; creates a new draft revision."""

    actor: str = Field(min_length=1, max_length=100)
    invoice_id: str | None = None
    delay_days: int | None = Field(default=None, ge=1, le=28)
    reason: str = ""


class ReviewSnapshot(BaseModel):
    """Compact comparison fields taken from the stored advisory revision."""

    decision: str | None = None
    funding_need_vnd: int | None = None
    safety_buffer_vnd: int | None = None
    product_id: str | None = None
    amount_vnd: int | None = None
    estimated_cost_vnd: int | None = None
    payoff_date: str | None = None
    ready: bool | None = None
    invoice_id: str | None = None
    delay_days: int | None = None
    original_collection_date: str | None = None
    revised_collection_date: str | None = None
    non_credit: OptimizeRequest | None = None
    non_credit_actions: list[str] = Field(default_factory=list)
    missing_documents: list[str] = Field(default_factory=list)


class RevisionOut(BaseModel):
    """One immutable revision of the advisory payload."""

    revision_id: str
    revision_no: int
    note: str
    overrides: dict[str, Any] = Field(default_factory=dict)
    created_by: str
    created_at: str
    snapshot: ReviewSnapshot = Field(default_factory=ReviewSnapshot)


class AuditEntry(BaseModel):
    """One audit-trail record: who did what, when, and why."""

    actor: str
    action: str
    reason: str
    revision_no: int
    created_at: str


class ReviewSessionOut(BaseModel):
    """Full review session state with revisions and audit trail."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    session_id: str
    sme_id: str
    status: ReviewStatus
    current_revision: int
    approved_revision: int | None = None
    published_revision: int | None = None
    created_by: str
    created_at: str
    revisions: list[RevisionOut] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    current_payload: dict[str, Any] = Field(default_factory=dict)
    state_token: str | None = Field(
        default=None,
        description=(
            "Token ký HMAC chứa trạng thái phiên (không có PII). Gửi lại trong header "
            "X-H4B-Review-State để instance serverless khác dựng lại phiên."
        ),
    )


class CustomerAdvisoryOut(BaseModel):
    """Customer-facing advisory exported strictly from an approved/published revision."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    session_id: str
    sme_id: str
    status: Literal["approved", "published"]
    exported_revision_no: int
    revision_id: str
    approved_by: str
    approved_at: str
    published_by: str | None = None
    published_at: str | None = None
    decision: str
    funding_need_13w_vnd: int
    funding_need_26w_vnd: int
    factual_deficit_vnd: int
    safety_buffer_vnd: int
    recommended_product: dict[str, Any] | None = None
    repayment_sources: list[RepaymentSource] = Field(default_factory=list)
    vpbank_alternative: dict[str, Any] | None = None
    scenario_applied: dict[str, Any] | None = None
    rm_note: str = ""
    missing_documents: list[str] = Field(default_factory=list)
    available_documents: list[str] = Field(default_factory=list)
    decision_rationale: str = ""
    customer_next_steps: list[str] = Field(default_factory=list)
    non_credit_actions: list[str] = Field(default_factory=list)
    provenance: Provenance
