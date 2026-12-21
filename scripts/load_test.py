"""Measure concurrent requests to a local IuuS demo backend without using a model."""

from __future__ import annotations

import argparse
import json
import math
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx

CASE = "SME0009"
ROUTES = (
    ("consent_status", "GET", f"/consent/{CASE}/status", None),
    ("diagnose", "GET", f"/diagnosis/{CASE}", None),
    ("non_credit", "POST", f"/diagnosis/{CASE}/optimize",
     {"levers": [{"lever": "von_chu", "amount_vnd": 100_000_000}]}),
    ("forecast", "GET", f"/cashflow/forecast/{CASE}", None),
    ("evaluate", "GET", f"/cashflow/evaluate/{CASE}", None),
    ("stress_test", "POST", f"/stress-test/{CASE}",
     {"invoice_id": "AR-SME0009-0055", "delay_days": 14}),
)
WORKSPACE_ROUTES = (
    ("portfolio", "GET", "/workspace/portfolio", None),
    ("history", "GET", f"/review/sessions?sme_id={CASE}", None),
    ("alerts", "GET", f"/workspace/{CASE}/alerts", None),
    ("saved_scenarios", "GET", f"/workspace/{CASE}/scenarios", None),
)


def percentile(samples: list[float], fraction: float) -> float | None:
    if not samples:
        return None
    return round(sorted(samples)[math.ceil(len(samples) * fraction) - 1], 1)


def measure(client: httpx.Client, concurrency: int, rounds: int, routes: tuple = ROUTES) -> dict:
    def send(route: tuple) -> tuple[str, str, float]:
        name, method, path, payload = route
        started = time.perf_counter()
        try:
            response = client.request(method, path, json=payload)
            code = str(response.status_code)
            if (
                name == "consent_status"
                and response.is_success
                and not response.json()["all_granted"]
            ):
                code = "consent_lost"
        except httpx.TransportError as error:
            code = type(error).__name__
        return name, code, 1000 * (time.perf_counter() - started)

    timings: dict[str, list[float]] = defaultdict(list)
    errors: Counter[str] = Counter()
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for name, code, elapsed in pool.map(send, routes * rounds):
            if code == "200":
                timings[name].append(elapsed)
            else:
                errors[f"{name}:{code}"] += 1
    elapsed = time.perf_counter() - started
    total = rounds * len(routes)
    return {
        "concurrency": concurrency,
        "requests": total,
        "seconds": round(elapsed, 2),
        "successful_per_second": round((total - errors.total()) / elapsed, 2),
        "errors": dict(errors),
        "by_route": {
            name: {
                "ok": len(timings[name]),
                "p50_ms": percentile(timings[name], 0.50),
                "p95_ms": percentile(timings[name], 0.95),
            }
            for name, *_ in routes
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 5, 10])
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--workspace", action="store_true", help="Include portfolio and history reads."
    )
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("Use a loopback demo backend.")
    if args.rounds < 1 or min(args.concurrency) < 1:
        parser.error("Rounds and concurrency must be positive.")

    base = args.base_url.rstrip("/")
    with httpx.Client(base_url=f"{base}/api/v1/", timeout=15, trust_env=False) as client:
        consent = client.post("consent", json={"sme_id": CASE, "channel": "sandbox_load_test"})
        consent.raise_for_status()
        client.headers["X-H4B-Consent"] = consent.json()["consent_token"]
        routes = ROUTES + WORKSPACE_ROUTES if args.workspace else ROUTES
        warmup = measure(client, 1, 1, routes)
        if warmup["errors"]:
            parser.error(f"Warmup failed: {warmup['errors']}")
        results = [measure(client, level, args.rounds, routes) for level in args.concurrency]
    report = json.dumps({"case": CASE, "model_calls": 0, "results": results}, indent=2)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    print(report)
    return int(any(run["errors"] for run in results))


if __name__ == "__main__":
    raise SystemExit(main())
