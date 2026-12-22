import { defineConfig, devices } from "@playwright/test";

/**
 * E2E cho 6 màn hình RM.
 * - Mặc định chạy với Vite dev (5173) + backend (8000) do người chạy khởi động sẵn,
 *   hoặc đặt E2E_START_SERVERS=1 để Playwright tự bật cả hai.
 * - E2E_BASE_URL=https://<deploy>.vercel.app để chạy trên bản deploy.
 * - PW_CHROMIUM_PATH để dùng Chrome có sẵn trên máy (CI/sandbox không tải được browser).
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:5173";
const startServers = process.env.E2E_START_SERVERS === "1";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL,
    locale: "vi-VN",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "laptop-1280", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } }, grep: /@responsive/ },
    { name: "tablet-1024", use: { ...devices["Desktop Chrome"], viewport: { width: 1024, height: 768 } }, grep: /@responsive/ },
  ],
  webServer: startServers
    ? [
        {
          command: "cd .. && uvicorn app.main:app --app-dir backend --port 8000",
          url: "http://127.0.0.1:8000/health",
          reuseExistingServer: true,
          timeout: 120_000,
          env: { H4B_APP_DB: process.env.H4B_APP_DB ?? "/tmp/h4b_e2e_app.sqlite" },
        },
        {
          command: process.env.E2E_FRONTEND_PREVIEW === "1"
            ? "npm run preview -- --port 5173 --strictPort"
            : "npm run dev",
          url: "http://localhost:5173",
          reuseExistingServer: true,
          timeout: 120_000,
        },
      ]
    : undefined,
});
