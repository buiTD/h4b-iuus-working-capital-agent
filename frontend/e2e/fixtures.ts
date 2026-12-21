import { expect, Page, test as base } from "@playwright/test";

/** Text shown by ErrorNotice when the backend answers 403 CONSENT_REQUIRED. */
export const CONSENT_ERROR = "Khách hàng chưa đồng ý chia sẻ dữ liệu";

export const STEPS = [
  "Hồ sơ & quyền truy cập",
  "Phân tích & Tối ưu",
  "Dự báo dòng tiền",
  "So sánh phương án",
  "Stress-test",
  "RM duyệt",
] as const;
export type Step = (typeof STEPS)[number];

export interface ApiLog {
  /** Responses with status >= 500 (always a bug). */
  serverErrors: string[];
  /** 403 CONSENT_REQUIRED responses (a granted case must never see them). */
  consentDenied: string[];
}

/**
 * Every test gets an `apiLog` that records server errors and unexpected consent denials;
 * the test fails at the end if any were seen (unless it opts out with `allowConsentDenied`).
 */
export const test = base.extend<{ apiLog: ApiLog; allowConsentDenied: boolean }>({
  allowConsentDenied: [false, { option: true }],
  apiLog: async ({ page, allowConsentDenied }, use) => {
    const log: ApiLog = { serverErrors: [], consentDenied: [] };
    page.on("response", async (response) => {
      const url = new URL(response.url());
      if (!url.pathname.startsWith("/api/")) return;
      const line = `${response.status()} ${response.request().method()} ${url.pathname}`;
      if (response.status() >= 500) log.serverErrors.push(line);
      if (response.status() === 403) {
        const body = await response.json().catch(() => ({}));
        if (body.error === "CONSENT_REQUIRED") log.consentDenied.push(line);
      }
    });
    await use(log);
    expect(log.serverErrors, "API trả lỗi 5xx").toEqual([]);
    if (!allowConsentDenied) expect(log.consentDenied, "403 CONSENT_REQUIRED sau khi đã cấp quyền").toEqual([]);
  },
});
export { expect };

export async function goStep(page: Page, step: Step) {
  await page.getByRole("navigation", { name: "Các bước tư vấn" }).getByRole("button", { name: step, exact: true }).click();
  await expect(page.locator(".workspace-breadcrumb strong")).toHaveText(step);
}

/** Open a case from the directory (or by code) and record consent through the drawer. */
export async function openCaseWithConsent(page: Page, smeId: string) {
  await page.goto("/");
  await expect(page.locator(".workspace-breadcrumb strong")).toBeVisible();
  const directButton = page.getByRole("button", { name: `Mở hồ sơ ${smeId}`, exact: true });
  await page.getByRole("button", { name: "Hồ sơ & quyền truy cập", exact: true }).click();
  if (await directButton.count()) {
    await directButton.first().click();
  } else {
    await page.getByLabel("Tìm hồ sơ SME").fill(smeId);
    await page.getByRole("button", { name: "Mở hồ sơ", exact: true }).click();
  }
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText("Nguồn dữ liệu được phép")).toBeVisible();
  await drawer.getByRole("button", { name: /Xác nhận quyền và bắt đầu|Tiếp tục phân tích/ }).click();
  await expect(page.locator(".top-consent.recorded")).toHaveText("Đã cấp quyền");
  await expect(page.locator(".top-context-id")).toHaveText(smeId);
}

export async function expectNoConsentError(page: Page) {
  await expect(page.getByText(CONSENT_ERROR)).toHaveCount(0);
}
