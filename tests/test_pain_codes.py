"""BR-03 / Section 8.6: deterministic P01-P16 tagging on the real dataset."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.diagnosis.pain_codes import PAIN_CATALOGUE, assign_pain_codes
from app.diagnosis.root_cause import DiagnosisEngine

DATA_ROOT = Path(__file__).resolve().parents[2] / "ai-working-capital-financing"
DEFAULT_REAL_DB = DATA_ROOT / "data" / "working_capital.sqlite"


def _locate_real_db() -> Path | None:
    env_db = os.environ.get("H4B_REAL_DATA_DB", "").strip()
    db_path = Path(env_db).expanduser().resolve() if env_db else DEFAULT_REAL_DB
    return db_path if db_path.exists() else None


REAL_DB_PATH = _locate_real_db()
pytestmark = pytest.mark.skipif(
    REAL_DB_PATH is None,
    reason="Real working_capital.sqlite dataset is not present locally (e.g., in GitHub CI).",
)


def _codes(sme_id: str) -> dict[str, bool]:
    assert REAL_DB_PATH is not None
    results, _, _ = assign_pain_codes(REAL_DB_PATH, sme_id)
    return {r.code: r.matched for r in results}


def test_returns_all_sixteen_codes_in_order() -> None:
    assert REAL_DB_PATH is not None
    results, _, _ = assign_pain_codes(REAL_DB_PATH, "SME0009")
    assert [r.code for r in results] == list(PAIN_CATALOGUE)
    assert len(results) == 16


def test_structural_case_tags_p16_critical() -> None:
    assert REAL_DB_PATH is not None
    report = DiagnosisEngine(REAL_DB_PATH).diagnose("SME0007")
    p16 = next(p for p in report.pain_codes if p.code == "P16")
    assert p16.matched is True
    assert p16.severity == "critical"
    assert p16.evidence["ebitda_negative_months"] == 12


def test_payroll_day5_urgency_flags_p11() -> None:
    """BRD F9: 115 profiles pay salaries on the 5th, two days after as-of."""
    assert REAL_DB_PATH is not None
    report = DiagnosisEngine(REAL_DB_PATH).diagnose("SME1339")
    p11 = next(p for p in report.pain_codes if p.code == "P11")
    assert p11.matched is True
    assert report.payroll_urgency is not None
    assert report.payroll_urgency.payroll_date == "2026-12-05"
    assert report.payroll_urgency.days_until == 2
    assert report.payroll_urgency.urgent is True


def test_missing_documents_tags_p08() -> None:
    codes = _codes("SME1305")
    assert codes["P08"] is True


def test_overdue_receivables_tags_p01() -> None:
    codes = _codes("SME0119")
    assert codes["P01"] is True


def test_anchor_buyers_exposed_in_report() -> None:
    assert REAL_DB_PATH is not None
    report = DiagnosisEngine(REAL_DB_PATH).diagnose("SME0009")
    assert report.anchor_buyers >= 1
    assert any(f.code == "anchor_buyer" for f in report.findings)


def test_no_harvest_no_p09_for_non_seasonal() -> None:
    codes = _codes("SME0009")
    assert codes["P09"] is False
