#!/usr/bin/env bash
# Chạy Playwright E2E trên mô hình "serverless": 2 backend, mỗi backend một app DB riêng
# (giống 2 instance Vercel có /tmp riêng), đứng sau proxy chia request luân phiên.
# Mọi luồng phải pass dù consent/phiên review được ghi ở instance khác.
#
#   bash scripts/e2e_serverless.sh            # chạy toàn bộ e2e
#   bash scripts/e2e_serverless.sh -g Consent # truyền thêm tham số cho playwright
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export H4B_DATA_DB="${H4B_DATA_DB:-$ROOT/backend/data/working_capital.sqlite}"
export H4B_CONSENT_MODE="${H4B_CONSENT_MODE:-token}"
TMP="$(mktemp -d)"
PIDS=()
cleanup() { kill "${PIDS[@]}" 2>/dev/null || true; rm -rf "$TMP"; }
trap cleanup EXIT

for port in 8001 8002; do
  H4B_APP_DB="$TMP/app_$port.sqlite" uvicorn app.main:app --app-dir "$ROOT/backend" --port "$port" \
    >"$TMP/backend_$port.log" 2>&1 &
  PIDS+=($!)
done
node "$ROOT/frontend/e2e/support/rr-proxy.mjs" 8000 8001 8002 >"$TMP/proxy.log" 2>&1 &
PIDS+=($!)
(cd "$ROOT/frontend" && npx vite --port 5173 --strictPort >"$TMP/vite.log" 2>&1) &
PIDS+=($!)

for _ in $(seq 60); do
  curl -sf http://127.0.0.1:8001/health >/dev/null && curl -sf http://127.0.0.1:8002/health >/dev/null \
    && curl -sf http://127.0.0.1:5173 >/dev/null && break
  sleep 1
done

cd "$ROOT/frontend"
npx playwright test "$@"
