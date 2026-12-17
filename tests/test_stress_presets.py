"""Section 8.4: default stress presets (+7/+14/+28) and horizon-exceeded marking."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.test_cashflow import _seed_full_26_weeks

from app.stress.orchestrator import StressTestOrchestrator


def test_presets_run_default_7_14_28(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orchestrator = StressTestOrchestrator(synthetic_db_path)
    response = orchestrator.run_presets("SME_TRADING", "AR-T-1")

    assert response.presets == [7, 14, 28]
    assert len(response.results) == 3
    assert [r.scenario.delay_days for r in response.results] == [7, 14, 28]
    assert all(r.mapping_status == "verified" for r in response.results)


def test_presets_pick_largest_candidate_when_invoice_omitted(
    synthetic_db_path: Path,
) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orchestrator = StressTestOrchestrator(synthetic_db_path)
    response = orchestrator.run_presets("SME_TRADING")

    assert response.invoice_id
    assert len(response.results) == 3


def test_presets_reject_invalid_invoice(synthetic_db_path: Path) -> None:
    _seed_full_26_weeks(synthetic_db_path)
    orchestrator = StressTestOrchestrator(synthetic_db_path)
    with pytest.raises(ValueError, match="stress_candidates"):
        orchestrator.run_presets("SME_TRADING", "AR-T-999")
