"""API integration tests for health, consent, mocks, and Appendix A eligibility."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_endpoint_ok(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["as_of_date"] == "2026-12-03"
    assert body["missing_tables"] == []


def test_mocks_require_consent_then_succeed_for_same_sme_only(client: TestClient) -> None:
    # 1. Before consent -> 403
    r_before = client.get("/api/v1/mocks/cic/SME_TRADING")
    assert r_before.status_code == 403
    assert r_before.json()["error"] == "CONSENT_REQUIRED"

    # 2. Record partial consent (cic only)
    r_consent = client.post(
        "/api/v1/consent",
        json={"sme_id": "SME_TRADING", "scopes": ["cic"], "granted_by": "rm_demo"},
    )
    assert r_consent.status_code == 201
    consent_id = r_consent.json()["consent_id"]

    # 3. CIC works, Core Banking still 403 (wrong scope), SME_HKD still 403 (cross-customer)
    r_cic = client.get("/api/v1/mocks/cic/SME_TRADING")
    assert r_cic.status_code == 200
    assert r_cic.json()["consent_id"] == consent_id
    assert "không phải kết quả thẩm định" in r_cic.json()["disclaimer"]

    r_core_denied = client.get("/api/v1/mocks/core-banking/SME_TRADING")
    assert r_core_denied.status_code == 403
    assert r_core_denied.json()["required_scope"] == "core_banking"

    r_other_sme = client.get("/api/v1/mocks/cic/SME_HKD")
    assert r_other_sme.status_code == 403

    # 4. Grant full scopes and verify core-banking + e-invoice + list consents
    r_full = client.post("/api/v1/consent", json={"sme_id": "SME_TRADING"})
    assert r_full.status_code == 201
    assert client.get("/api/v1/mocks/core-banking/SME_TRADING").status_code == 200
    assert client.get("/api/v1/mocks/e-invoice/SME_TRADING").status_code == 200
    assert len(client.get("/api/v1/consent/SME_TRADING").json()) == 2
    assert client.get("/api/v1/consent/SME_HKD").json() == []


def test_unknown_sme_returns_404_after_consent(client: TestClient) -> None:
    client.post("/api/v1/consent", json={"sme_id": "SME9999"})
    resp = client.get("/api/v1/mocks/cic/SME9999")
    assert resp.status_code == 404
    assert resp.json()["error"] == "SME_NOT_FOUND"


def test_eligibility_endpoints_enforce_consent_and_return_rule_details(client: TestClient) -> None:
    # Requires consent first
    assert client.get("/api/v1/eligibility/SME_TRADING").status_code == 403

    client.post("/api/v1/consent", json={"sme_id": "SME_TRADING", "scopes": ["cic"]})
    r_case = client.get("/api/v1/eligibility/SME_TRADING")
    assert r_case.status_code == 200
    data = r_case.json()
    assert data["in_scope_total"] == 4  # P-EXIST, P-VCB-OD, P-TCB-OD, P-VPB-REV
    eligible_ids = {p["ma_san_pham"] for p in data["eligible_products"]}
    assert eligible_ids == {"P-EXIST", "P-TCB-OD", "P-VPB-REV"}
    assert data["vpbank_eligible_products"] == ["P-VPB-REV"]

    r_with_oos = client.get("/api/v1/eligibility/SME_TRADING?include_out_of_scope=true")
    assert len(r_with_oos.json()["out_of_scope_products"]) == 4

    r_pair = client.get("/api/v1/eligibility/SME_TRADING/P-VCB-OD")
    assert r_pair.status_code == 200
    assert r_pair.json()["eligible"] is False
    assert r_pair.json()["first_rule_id"] == "A8"

    assert client.get("/api/v1/eligibility/SME_TRADING/P-NOT-REAL").status_code == 404

    # Household business SME_HKD (chi_vpbank, f_and_b, no e-invoice)
    client.post("/api/v1/consent", json={"sme_id": "SME_HKD", "scopes": ["cic"]})
    r_hkd = client.get("/api/v1/eligibility/SME_HKD")
    assert r_hkd.status_code == 200
    hkd_data = r_hkd.json()
    assert [p["ma_san_pham"] for p in hkd_data["eligible_products"]] == ["P-VPB-HKD"]
