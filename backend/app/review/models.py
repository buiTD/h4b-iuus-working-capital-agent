"""Typed models for the RM review & approval workflow."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER

ReviewStatus = Literal["draft", "in_review", "returned", "approved", "published"]


class ReviewSessionCreate(BaseModel):
    """Create a review session by snapshotting the current engine analysis."""

    sme_id: str
    created_by: str = Field(min_length=1, max_length=100)


class ReviewActionRequest(BaseModel):
    """Generic review action (submit / return / approve / publish)."""

    actor: str = Field(min_length=1, max_length=100)
    reason: str = ""


class ReviewEditRequest(BaseModel):
    """RM edits the recommended amount/product; creates a new revision."""

    actor: str = Field(min_length=1, max_length=100)
    note: str = ""
    amount_vnd: int | None = Field(default=None, ge=0)
    ma_san_pham: str | None = None


class RevisionOut(BaseModel):
    """One immutable revision of the advisory payload."""

    revision_id: str
    revision_no: int
    note: str
    overrides: dict[str, Any] = Field(default_factory=dict)
    created_by: str
    created_at: str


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
    published_revision: int | None = None
    created_by: str
    created_at: str
    revisions: list[RevisionOut] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    current_payload: dict[str, Any] = Field(default_factory=dict)
