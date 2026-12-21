"""E2E verification of the 5 mandatory demo scenarios against the live API.

Works in both consent modes: the consent_token returned by POST /api/v1/consent is sent
as ``X-H4B-Consent`` on every call (required when ``H4B_CONSENT_MODE=token``, harmless in
store mode), and review state tokens are echoed back as ``X-H4B-Review-State``.

Usage:
    python scripts/e2e_demo.py                       # http://127.0.0.1:8001
    python scripts/e2e_demo.py --base https://<app>.vercel.app
    H4B_E2E_BASE=https://<app>.vercel.app python scripts/e2e_demo.py
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any

import httpx

DEFAULT_BASE = "http://127.0.0.1:8001"
SCENARIOS = ["SME0009", "SME1091", "SME0007", "SME1305", "SME1339"]


class StepFailed(RuntimeError):
    """A call returned an unexpected status; message carries status and body excerpt."""


def _json(resp: httpx.Response, step: str, expected: tuple[int, ...] = (200,)) -> Any:
    if resp.status_code not in expected:
        raise StepFailed(f"{step}: HTTP {resp.status_code} {resp.text[:200]}")
    return resp.json()


def run_case(client: httpx.Client, sme: str) -> None:
    grant = _json(
        client.post(
            "/api/v1/consent",
            json={
                "sme_id": sme,
                "scopes": ["cic", "core_banking", "e_invoice"],
                "granted_by": "e2e_test",
                "channel": "script",
            },
        ),
        "consent",
        expected=(200, 201),
    )
    headers = {"X-H4B-Consent": grant["consent_token"]} if grant.get("consent_token") else {}

    def get(path: str, step: str, **kw: Any) -> Any:
        return _json(client.get(path, headers=headers, **kw), step)

    def post(path: str, step: str, extra: dict[str, str] | None = None, **kw: Any) -> Any:
        return _json(
            client.post(path, headers={**headers, **(extra or {})}, **kw),
            step,
            expected=(200, 201),
        )

    diag = get(f"/api/v1/diagnosis/{sme}", "diagnosis")
    pain = [p["code"] for p in diag["pain_codes"] if p["matched"]]
    print(
        f"diagnosis: need26={diag['funding_need_26w_vnd']:,} "
        f"findings={[f['code'] for f in diag['findings']]} pain={pain} "
        f"payroll_urgent={(diag['payroll_urgency'] or {}).get('urgent')} "
        f"anchors={diag['anchor_buyers']}"
    )

    analysis = get(f"/api/v1/cashflow/analyze/{sme}", "analyze")
    top = analysis.get("top_option")
    branch = analysis.get("decision_branch") or {}
    gate = analysis.get("structural_gate") or {}
    top_info = (
        (top["ma_san_pham"], top["amount_vnd"], top["days_used"], top["score"], top["ready"])
        if top
        else None
    )
    print(
        f"analyze: decision={analysis['decision']} branch={branch.get('branch')} "
        f"rm_review={gate.get('rm_review_required')} "
        f"need26={analysis['forecast']['funding_need_26w_vnd']:,} "
        f"top={top_info} "
        f"ranked={len(analysis['ranked_options'])} "
        f"vpbank_alt={(analysis['vpbank_alternative'] or {}).get('ma_san_pham')}"
    )
    checklist_missing = [c["ma_ho_so"] for c in analysis.get("checklist", []) if c["missing"]]
    print(f"checklist missing: {checklist_missing}")

    candidates = analysis["stress_candidates"]
    if candidates:
        body = post(
            f"/api/v1/stress-test/{sme}/presets",
            "stress presets",
            params={"invoice_id": candidates[0]["record_id"]},
        )
        print(
            f"stress presets {body['presets']} on {body['invoice_id']}: "
            f"broken={[r['repayment_broken'] for r in body['results']]} "
            f"mapping={[r['mapping_status'] for r in body['results']]}"
        )

    chat = post(
        f"/api/v1/advisory/{sme}/chat",
        "chat",
        json={"message": "Vì sao doanh nghiệp thiếu tiền?"},
    )
    print(f"chat: action={chat['action']} llm_used={chat['llm_used']}")

    sess = post(
        "/api/v1/review/sessions", "review create", json={"sme_id": sme, "created_by": "e2e_test"}
    )
    sid = sess["session_id"]
    for action, actor in (("submit", "e2e_maker"), ("approve", "e2e_checker"), ("publish", "e2e")):
        payload = {"actor": actor}
        if action in {"approve", "publish"}:
            payload["revision_no"] = sess["current_revision"]
        if action == "approve":
            payload["confirmations"] = {
                "funding_and_repayment": True,
                "risks_and_documents": True,
                "customer_summary": True,
            }
        sess = post(
            f"/api/v1/review/sessions/{sid}/{action}",
            f"review {action}",
            extra={"X-H4B-Review-State": sess["state_token"]} if sess.get("state_token") else None,
            json=payload,
        )
    if sess["status"] != "published":
        raise StepFailed(f"review: status {sess['status']} sau publish")
    print(f"review: {sid} -> published (audit {len(sess['audit_trail'])} entries)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.environ.get("H4B_E2E_BASE", DEFAULT_BASE))
    args = parser.parse_args()

    client = httpx.Client(base_url=args.base.rstrip("/"), timeout=60)
    failures: list[str] = []
    for sme in SCENARIOS:
        print(f"\n=== {sme} ===")
        try:
            run_case(client, sme)
        except (StepFailed, httpx.HTTPError, KeyError) as exc:
            failures.append(f"{sme}: {exc}")
            print(f"FAILED: {exc}")

    print("\nFAILURES:", failures if failures else "none")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
