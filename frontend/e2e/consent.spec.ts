import { CONSENT_ERROR, expect, expectNoConsentError, goStep, openCaseWithConsent, STEPS, test } from "./fixtures";

test.describe("Consent gate (BR-12, UC-06)", () => {
  test("các bước sau bị khóa khi chưa cấp quyền", async ({ page }) => {
    // Backend chạy một tiến trình (store mode) có thể còn consent từ test trước.
    await page.request.post("/api/v1/consent/SME0009/revoke");
    await page.goto("/");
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

  test("tải lại trang vẫn giữ quyền đã cấp trong phiên làm việc", async ({ page }) => {
    await openCaseWithConsent(page, "SME1091");
    await page.reload();
    await page.getByRole("button", { name: "Mở hồ sơ SME1091", exact: true }).first().click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Đã ghi nhận")).toBeVisible();
    await drawer.getByRole("button", { name: "Tiếp tục phân tích" }).click();
    await goStep(page, "Dự báo dòng tiền");
    await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();
    await expectNoConsentError(page);
  });

  test.describe(() => {
    test.use({ allowConsentDenied: true });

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
