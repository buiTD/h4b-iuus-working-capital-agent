import type { Locator, Page } from "@playwright/test";
import { expect, goStep, openCaseWithConsent, test, type Step } from "./fixtures";

async function wheelDown(page: Page, area: Locator) {
  const previous = await area.evaluate((element) => element.scrollTop);
  const box = await area.boundingBox();
  if (!box) throw new Error("Scrollable area is not visible");
  await page.mouse.move(box.x + Math.min(28, box.width / 2), box.y + box.height / 2);
  await page.mouse.wheel(0, 400);
  await expect.poll(() => area.evaluate((element) => element.scrollTop)).toBeGreaterThan(previous);
}

test("six workspace tabs scroll independently of the navigation on a short laptop", async ({ page, apiLog }) => {
  await page.setViewportSize({ width: 1280, height: 490 });
  await openCaseWithConsent(page, "SME0009");
  const navigation = page.getByRole("navigation", { name: "Các bước tư vấn" });
  const main = page.getByRole("main", { name: "Nội dung hồ sơ" });
  await navigation.getByRole("button", { name: "Danh mục doanh nghiệp" }).click();
  await expect(main.getByRole("table")).toBeVisible();
  await wheelDown(page, main);

  const steps: Step[] = ["Hồ sơ & quyền truy cập", "Phân tích & Tối ưu", "Dự báo dòng tiền", "So sánh phương án", "Stress-test"];
  for (const step of steps) {
    await goStep(page, step);
    await expect.poll(() => main.evaluate((element) => element.scrollTop)).toBe(0);
    if (step === "Stress-test") {
      await page.getByRole("button", { name: "Đóng trợ lý" }).click();
      await page.getByRole("button", { name: "Chạy +7 / +14 / +28 ngày" }).click();
      await expect(page.getByRole("button", { name: "+28 ngày", exact: true })).toBeVisible();
    }
    await expect.poll(() => main.evaluate((element) => element.scrollHeight - element.clientHeight)).toBeGreaterThan(0);
    await wheelDown(page, main);
  }

  const sidebar = page.locator(".workspace-sidebar");
  await sidebar.evaluate((element) => { element.scrollTop = 0; });
  expect(await sidebar.evaluate((element) => element.scrollWidth)).toBe(await sidebar.evaluate((element) => element.clientWidth));
  const mainScroll = await main.evaluate((element) => element.scrollTop);
  await wheelDown(page, sidebar);
  await expect(navigation.getByRole("button", { name: "Bàn giao hồ sơ" })).toBeInViewport();
  expect(await main.evaluate((element) => element.scrollTop)).toBe(mainScroll);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  expect(apiLog.serverErrors).toEqual([]);
});

test("mobile stress-test scrolls and keeps chat available on demand", async ({ page }) => {
  await openCaseWithConsent(page, "SME0009");
  await page.setViewportSize({ width: 390, height: 610 });
  await goStep(page, "Stress-test");
  const main = page.getByRole("main", { name: "Nội dung hồ sơ" });
  const panel = page.getByRole("complementary", { name: "Trợ lý Stress-test" });
  await expect(panel).toBeHidden();
  await expect(page.getByLabel("Khoản thu (hóa đơn)")).toBeVisible();
  await wheelDown(page, main);
  await page.getByRole("button", { name: "Trợ lý Stress-test", exact: true }).click();
  await expect(panel.getByLabel("Câu hỏi cho trợ lý")).toBeInViewport();
  await panel.getByRole("button", { name: "Đóng trợ lý" }).click();
  await expect(panel).toBeHidden();
  await main.focus();
  await main.press("End");
  await expect(main.locator("footer")).toBeInViewport();
});
