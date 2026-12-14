"""Typed models for the advisory chat endpoint."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import AS_OF_DATE, NON_APPROVAL_DISCLAIMER
from app.diagnosis.models import DiagnosisReport
from app.stress.models import StressTestResponse


class AdvisoryChatRequest(BaseModel):
    """Free-text question from the RM."""

    message: str = Field(min_length=1, max_length=2000)


class AdvisoryChatResponse(BaseModel):
    """Guardrailed advisory reply; all numbers come from the deterministic engine."""

    is_mock: bool = True
    as_of_date: str = AS_OF_DATE
    disclaimer: str = NON_APPROVAL_DISCLAIMER
    sme_id: str
    action: str
    reply: str
    llm_used: bool
    stress_result: StressTestResponse | None = None
    diagnosis: DiagnosisReport | None = None
