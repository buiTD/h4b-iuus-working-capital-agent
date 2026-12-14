"""E2E verification of the 4 mandatory demo scenarios against the live API."""

from __future__ import annotations

import json
import sys

import httpx

BASE = "http://127.0.0.1:8001"
SCENARIOS = ["SME0009", "SME1091", "SME0007", "SME1305"]


def main() -> int:
    client = httpx.Client(base_url=BASE, timeout=60)
    failures: list[str] = []
    for sme in SCENARIOS:
        print(f"\n=== {sme} ===")
        r = client.post(
            "/api/v1/consent",
            json={
                "sme_id": sme,
                "scopes": ["cic", "core_banking", "e_invoice"],
                "granted_by": "e2e_test",
                "channel": "script",
            },
        )
        if r.status_code != 201:
            failures.append(f"{sme}: consent {r.status_code}")
            continue

        diag = client.get(f"/api/v1/diagnosis/{sme}").json()
        print(
            f"diagnosis: need26={diag['funding_need_26w_vnd']:,} "
            f"findings={[f['code'] for f in diag['findings']]} "
            f"levers={[lever['lever'] for lever in diag['levers']]}"
        )

        analysis = client.get(f"/api/v1/cashflow/analyze/{sme}").json()
        top = analysis.get("top_option")
        print(
            f"analyze: decision={analysis['decision']} "
            f"need26={analysis['forecast']['funding_need_26w_vnd']:,} "
            f"top={(top['ma_san_pham'], top['amount_vnd'], top['score']) if top else None} "
            f"ranked={len(analysis['ranked_options'])} "
            f"vpbank_alt={(analysis['vpbank_alternative'] or {}).get('ma_san_pham')}"
        )

        candidates = analysis["stress_candidates"]
        if candidates:
            st = client.post(
                f"/api/v1/stress-test/{sme}",
                json={"invoice_id": candidates[0]["record_id"], "delay_days": 14},
            )
            if st.status_code != 200:
                failures.append(f"{sme}: stress {st.status_code} {st.text[:200]}")
            else:
                body = st.json()
                print(
                    f"stress({candidates[0]['record_id']}, 14d): "
                    f"broken={body['repayment_broken']} "
                    f"actions={[a['action'] for a in body['adjustments']]}"
                )

        chat = client.post(
            f"/api/v1/advisory/{sme}/chat",
            json={"message": "Vì sao doanh nghiệp thiếu tiền?"},
        )
        print(f"chat: action={chat.json()['action']} llm_used={chat.json()['llm_used']}")

        sess = client.post(
            "/api/v1/review/sessions", json={"sme_id": sme, "created_by": "e2e_test"}
        ).json()
        sid = sess["session_id"]
        client.post(f"/api/v1/review/sessions/{sid}/submit", json={"actor": "e2e_test"})
        client.post(f"/api/v1/review/sessions/{sid}/approve", json={"actor": "e2e_test"})
        pub = client.post(f"/api/v1/review/sessions/{sid}/publish", json={"actor": "e2e_test"})
        if pub.json()["status"] != "published":
            failures.append(f"{sme}: publish failed")
        else:
            print(f"review: {sid} -> published (audit {len(pub.json()['audit_trail'])} entries)")

    print("\nFAILURES:", failures if failures else "none")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
