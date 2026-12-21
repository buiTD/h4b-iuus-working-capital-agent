import { CONSENT_ERROR, expect, expectNoConsentError, goStep, openCaseWithConsent, STEPS, test } from "./fixtures";

test.describe("Consent gate (BR-12, UC-06)", () => {
  test("các bước sau bị khóa khi chưa cấp quyền", async ({ page }) => {
    // Backend chạy một tiến trình (store mode) có thể còn consent từ test trước.
    await page.request.post("/api/v1/consent/SME0009/revoke");
    await page.goto("/");
    await goStep(page, "Hồ sơ & quyền truy cập");
    await expect(page.locator(".top-consent")).toHaveText("Chưa cấp quyền");
    await page.getByRole("navigation", { name: "Các bước tư vấn" }).getByRole("button", { name: "Dự báo dòng tiền" }).click();
    await expect(page.getByRole("dialog").getByText("Nguồn dữ liệu được phép")).toBeVisible();
    await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("Hồ sơ & quyền truy cập");
  });

  test("cấp quyền xong đi qua cả 6 bước nhiều lần không bị chặn", async ({ page }) => {
    await openCaseWithConsent(page, "SME0009");
    await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("Phân tích & Tối ưu");
    for (let round = 0; round < 3; round += 1) {
      for (const step of STEPS) {
        await goStep(page, step);
        await expectNoConsentError(page);
      }
    }
    await goStep(page, "Dự báo dòng tiền");
    await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();
    await goStep(page, "Stress-test");
    await expect(page.getByLabel("Khoản thu (hóa đơn)")).toBeVisible();
    await expectNoConsentError(page);
  });

  test("tải lại trang giữ đúng hồ sơ, màn hình và quyền đã cấp", async ({ page }) => {
    await openCaseWithConsent(page, "SME1091");
    await goStep(page, "Dự báo dòng tiền");
    await page.reload();
    await expect(page.locator(".top-context-id")).toHaveText("SME1091");
    await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("Dự báo dòng tiền");
    await expect(page.locator(".top-consent")).toHaveText("Đã cấp quyền");
    await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();
    await expectNoConsentError(page);
  });

  test("cấp quyền, chạy tối ưu phi tín dụng rồi tiếp tục dự báo và so sánh", async ({ page }) => {
    await openCaseWithConsent(page, "SME0009");
    await page.locator(".sim-toggle input").first().check();
    const evaluated = page.waitForResponse((res) =>
      res.url().endsWith("/diagnosis/SME0009/optimize") && res.request().method() === "POST");
    await page.getByRole("button", { name: "Chạy mô phỏng", exact: true }).click();
    expect((await evaluated).ok()).toBe(true);
    await expect(page.getByText("Bạn có thể mang kết quả này", { exact: false })).toBeVisible();
    await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("Phân tích & Tối ưu");
    await goStep(page, "Dự báo dòng tiền");
    await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();
    await expect(page.locator(".decision-banner").filter({ visible: true })).toContainText("270–365 ngày");
    await expect(page.getByText("Nhánh 4b", { exact: true })).toHaveCount(0);
    await goStep(page, "Phân tích & Tối ưu");
    await page.getByRole("button", { name: "So sánh với phương án vay" }).click();
    await expect(page.getByRole("heading", { name: "Bảng xếp hạng phương án" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Nhu cầu vốn trước và sau mô phỏng" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Khi nào nên ưu tiên VPBank?" })).toBeVisible();
    const recalculated = page.waitForResponse((res) =>
      res.url().endsWith("/cashflow/evaluate/SME0009") && res.request().method() === "POST");
    await page.getByRole("button", { name: "Áp dụng và tính lại phương án vay" }).click();
    const comparison = await (await recalculated).json();
    expect(comparison.forecast.funding_need_26w_vnd).toBeLessThan(5_306_000_000);
    const checkedStress = page.waitForResponse((res) =>
      res.url().endsWith("/stress-test/SME0009") && res.request().method() === "POST");
    await goStep(page, "Stress-test");
    await page.getByRole("button", { name: "+14 ngày", exact: true }).click();
    const stress = await (await checkedStress).json();
    expect(stress.comparison.baseline_funding_need_26w_vnd).toBe(comparison.forecast.funding_need_26w_vnd);
    await page.getByRole("button", { name: /Chuyển duyệt kịch bản \+14 ngày/ }).click();
    await page.getByRole("button", { name: "Tạo phiên review" }).click();
    await expect(page.getByRole("heading", { name: "Giả định phi tín dụng của phiên" })).toBeVisible();
    await expect(page.locator(".top-consent")).toHaveText("Đã cấp quyền");
    await expectNoConsentError(page);
  });

  test.describe(() => {
    test.use({ allowConsentDenied: true });

    test("phản hồi 403 đến muộn không xóa quyền vừa gia hạn", async ({ page }) => {
      await openCaseWithConsent(page, "SME0009");
      await page.locator(".sim-toggle input").first().check();
      const path = "**/api/v1/diagnosis/SME0009/optimize";
      let unblock!: () => void;
      const wait = new Promise<void>((resolve) => { unblock = resolve; });
      await page.route(path, async (route) => {
        await wait;
        await route.fulfill({
          status: 403,
          json: { error: "CONSENT_REQUIRED", sme_id: "SME0009", detail: "Quyền cũ đã hết hạn" },
        });
      });
      const started = page.waitForRequest((request) => request.url().endsWith("/diagnosis/SME0009/optimize"));
      await page.getByRole("button", { name: "Chạy mô phỏng", exact: true }).click();
      await started;
      await page.evaluate(async () => {
        const r = await fetch("/api/v1/consent", {
          method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sme_id: "SME0009" }),
        });
        const grant = await r.json();
        sessionStorage.setItem("h4b.consent.SME0009", grant.consent_token);
      });
      const ended = page.waitForResponse((res) => res.url().endsWith("/diagnosis/SME0009/optimize"));
      unblock();
      expect((await ended).status()).toBe(403);
      await expect(page.getByRole("button", { name: "Chạy mô phỏng", exact: true })).toBeEnabled();
      await expect(page.locator(".top-consent")).toHaveText("Đã cấp quyền");
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await goStep(page, "Dự báo dòng tiền");
      await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();
    });

    test("thu hồi quyền chặn ngay mọi bước và API", async ({ page }) => {
      await openCaseWithConsent(page, "SME0007");
      await goStep(page, "Hồ sơ & quyền truy cập");
      await page.getByRole("button", { name: /Thu hồi/ }).click();
      await expect(page.locator(".top-consent")).toHaveText("Chưa cấp quyền");
      await page.getByRole("navigation", { name: "Các bước tư vấn" }).getByRole("button", { name: "Stress-test" }).click();
      await expect(page.getByRole("dialog").getByText("Nguồn dữ liệu được phép")).toBeVisible();
      const status = await page.evaluate(async () => {
        const token = sessionStorage.getItem("h4b.consent.SME0007");
        const res = await fetch("/api/v1/cashflow/forecast/SME0007", { headers: token ? { "X-H4B-Consent": token } : {} });
        return res.status;
      });
      expect(status).toBe(403);
    });

    test("mất quyền giữa chừng: hiện yêu cầu xác nhận lại và tiếp tục đúng bước", async ({ page }) => {
      await openCaseWithConsent(page, "SME0009");
      await goStep(page, "Dự báo dòng tiền");
      await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();

      // Simulate what happens on serverless: server-side consent disappears/expires
      // while the UI still shows "Đã cấp quyền".
      await page.evaluate(async () => {
        const token = sessionStorage.getItem("h4b.consent.SME0009");
        await fetch("/api/v1/consent/SME0009/revoke", { method: "POST", headers: token ? { "X-H4B-Consent": token } : {} });
        sessionStorage.removeItem("h4b.consent.SME0009");
      });
      // The step loads data on entry; the server now answers 403 CONSENT_REQUIRED.
      await goStep(page, "So sánh phương án");

      const drawer = page.getByRole("dialog");
      await expect(drawer.getByText("Cần xác nhận lại quyền truy cập")).toBeVisible();
      await drawer.getByRole("button", { name: "Xác nhận lại quyền truy cập" }).click();
      await expect(page.locator(".top-consent.recorded")).toHaveText("Đã cấp quyền");
      await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("So sánh phương án");
      const evaluate = page.getByRole("button", { name: "Đánh giá sản phẩm" });
      if (await evaluate.isVisible()) await evaluate.click();
      await expect(page.getByText("Bảng xếp hạng phương án")).toBeVisible();
      await expect(page.getByText(CONSENT_ERROR)).toHaveCount(0);
    });
  });
});
