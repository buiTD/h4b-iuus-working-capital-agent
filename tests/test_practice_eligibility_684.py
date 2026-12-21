"""Verification against all 684 pairs in practice_set/practice_t1_eligibility.csv."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from _real_data import SKIP_PRACTICE_REASON, locate_practice_csv, locate_real_db

from app.rules.appendix_a import ELIGIBLE_REASON, AppendixARuleEngine


def _locate_practice_assets() -> tuple[Path, Path] | None:
    db_path = locate_real_db()
    csv_path = locate_practice_csv("practice_t1_eligibility.csv", db_path)
    if db_path is None or csv_path is None:
        return None
    return db_path, csv_path


ASSETS = _locate_practice_assets()

pytestmark = pytest.mark.skipif(ASSETS is None, reason=SKIP_PRACTICE_REASON)


def test_matches_all_684_practice_eligibility_pairs() -> None:
    assert ASSETS is not None
    db_path, csv_path = ASSETS
    engine = AppendixARuleEngine(db_path)

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 684

    mismatches: list[tuple[str, str, int, bool, str | None, str]] = []
    for row in rows:
        case_id = row["case_id"].strip()
        product_id = row["ma_san_pham"].strip()
        expected_ok = row["phu_hop"].strip() == "1"

        result = engine.evaluate_pair(case_id, product_id)
        if result.eligible != expected_ok:
            mismatches.append(
                (
                    case_id,
                    product_id,
                    int(expected_ok),
                    result.eligible,
                    result.first_rule_id,
                    result.first_reason,
                )
            )
        elif result.eligible:
            assert result.first_rule_id is None
            assert result.first_reason == ELIGIBLE_REASON
            assert result.all_violations == []
        else:
            assert result.first_rule_id in {
                "A1",
                "A2",
                "A3",
                "A4",
                "A5",
                "A6",
                "A7",
                "A8",
                "A9",
                "A10",
            }
            assert result.first_reason != ""

    assert mismatches == [], f"Found {len(mismatches)} eligibility mismatches: {mismatches[:5]}"


def test_demo_situations_eligibility_snapshots() -> None:
    assert ASSETS is not None
    db_path, _ = ASSETS
    engine = AppendixARuleEngine(db_path)

    # 1. SME0009 (Market, hang_ton 15.16B)
    sme0009 = engine.evaluate_case("SME0009")
    assert sme0009.in_scope_total == 14
    assert {p.ma_san_pham for p in sme0009.eligible_products} == {
        "P-EXIST",
        "P-TCB-OD",
        "P-MB-WC",
        "P-VPB-REV",
        "P-NV-FAST",
    }
    assert sme0009.vpbank_eligible_products == ["P-VPB-REV"]

    # 2. SME1091 (VPBank scope, CIC 2, confirmed AR 5.52B, no collateral)
    sme1091 = engine.evaluate_case("SME1091")
    assert sme1091.in_scope_total == 12
    assert {p.ma_san_pham for p in sme1091.eligible_products} == {
        "P-VPB-LIMIT",
        "P-VPB-OD-HDDT",
        "P-VPB-FACT",
        "P-VPB-GROW",
    }
    vpb_rev = next(p for p in sme1091.ineligible_products if p.ma_san_pham == "P-VPB-REV")
    assert vpb_rev.first_rule_id == "A10"

    # 3. SME0007 (Market, eligible at banks but thin margin -> later rejected)
    sme0007 = engine.evaluate_case("SME0007")
    assert sme0007.in_scope_total == 14
    assert sme0007.eligible_count == 6
    assert sme0007.vpbank_eligible_products == ["P-VPB-REV"]

    # 4. SME1301 (Household business, VPBank scope)
    sme1301 = engine.evaluate_case("SME1301")
    assert sme1301.loai_hinh == "Hộ kinh doanh"
    assert sme1301.in_scope_total == 12
    # All enterprise-only products must be blocked by A1
    for p in sme1301.ineligible_products:
        if any(v.code == "SEGMENT_MISMATCH_ENTERPRISE_ONLY" for v in p.all_violations):
            assert p.first_rule_id == "A1"
