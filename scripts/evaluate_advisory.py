"""Measure advisory routing on SME0009 with a sandbox or an assigned test RM."""

from __future__ import annotations

import argparse
import json
from statistics import mean
from time import perf_counter, sleep
from typing import Any

import httpx
from workspace_auth import workspace_headers

SME = "SME0009"


def evaluate(client: httpx.Client, interval: float) -> dict[str, Any]:
    grant = client.post(
        "/api/v1/consent",
        json={
            "sme_id": SME,
            "scopes": ["core_banking", "cic", "e_invoice"],
            "granted_by": "rm_eval",
            "channel": "script",
        },
    )
    grant.raise_for_status()
    token = grant.json().get("consent_token")
    headers = {"X-H4B-Consent": token} if token else {}
    analysis = client.get(f"/api/v1/cashflow/analyze/{SME}", headers=headers)
    analysis.raise_for_status()
    candidates = analysis.json()["stress_candidates"]
    if len(candidates) < 2:
        raise ValueError("This evaluation requires at least two stress-test candidates.")
    top, other = (candidate["record_id"] for candidate in candidates[:2])
    # The follow-up uses the exact invoice from the preceding labeled case.
    scenarios = [
        ("explicit", f"Nếu hóa đơn {other} về chậm 7 ngày thì sao?", "stress_test", other, 7),
        ("implicit", "Nếu khoản thu lớn nhất về chậm 14 ngày thì sao?", "stress_test", top, 14),
        ("follow_up", "Nếu tăng lên 21 ngày thì sao?", "stress_test", top, 21),
        ("clarification", f"Thử chậm thanh toán hóa đơn {other} giúp tôi", "clarify", None, None),
        ("explain", "Vì sao doanh nghiệp đang thiếu vốn?", "explain", None, None),
        ("optimize", "Mô phỏng bổ sung vốn chủ 200 triệu đồng", "optimize", None, None),
    ]
    rows: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for index, (name, question, action, invoice, days) in enumerate(scenarios):
        if index and interval:
            sleep(interval)
        tick = perf_counter()
        reply = client.post(
            f"/api/v1/advisory/{SME}/chat",
            headers=headers,
            json={"message": question, "context": previous if name == "follow_up" else None},
        )
        elapsed = round((perf_counter() - tick) * 1000)
        reply.raise_for_status()
        body = reply.json()
        stress = body.get("stress_result")
        row: dict[str, Any] = {
            "case": name,
            "expected_action": action,
            "observed_action": body["action"],
            "action_correct": body["action"] == action,
            "model": (body.get("model_usage") or {}).get("model"),
            "llm_used": body["llm_used"],
            "fallback_reason": body.get("fallback_reason"),
            "latency_ms": elapsed,
            "trace_id": body.get("trace_id"),
        }
        if stress:
            scenario = stress["scenario"]
            previous = {
                "sme_id": SME,
                "invoice_id": scenario["invoice_id"],
                "delay_days": scenario["delay_days"],
            }
        if invoice and days:
            row["invoice_correct"] = bool(stress and stress["scenario"]["invoice_id"] == invoice)
            row["days_correct"] = bool(stress and stress["scenario"]["delay_days"] == days)
            manual = client.post(
                f"/api/v1/stress-test/{SME}",
                headers=headers,
                json={"invoice_id": invoice, "delay_days": days},
            )
            manual.raise_for_status()
            expected = manual.json()
            row["numeric_parity"] = bool(
                row["invoice_correct"]
                and row["days_correct"]
                and all(stress[key] == expected[key] for key in ("comparison", "repayment_status"))
            )
        if name == "clarification":
            clarification = body.get("clarification") or {}
            row["asked_for_missing_days"] = (
                body["action"] == "clarify"
                and clarification.get("invoice_id") == other
                and clarification.get("delay_days") is None
            )
        if name == "optimize":
            opt = body.get("optimization") or {}
            row["owner_capital_correct"] = (
                any(
                    lever.get("lever") == "von_chu" and lever.get("amount_vnd") == 200_000_000
                    for lever in (opt.get("non_credit") or {}).get("levers", [])
                )
                if "non_credit" in opt
                else ("200.000.000" in " ".join(opt.get("applied_levers", [])))
            )
        rows.append(row)
    return {
        "case": SME,
        "tested_turns": len(rows),
        "action_matches": sum(row["action_correct"] for row in rows),
        "accepted_model_turns": sum(row["llm_used"] for row in rows),
        "mean_http_latency_ms": round(mean(row["latency_ms"] for row in rows)),
        "turns": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--interval", type=float, default=0.0)
    args = parser.parse_args()
    with httpx.Client(base_url=args.base.rstrip("/"), timeout=60) as client:
        with workspace_headers(client, "rm") as roles:
            client.headers.update(roles["rm"])
            print(json.dumps(evaluate(client, args.interval), ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
