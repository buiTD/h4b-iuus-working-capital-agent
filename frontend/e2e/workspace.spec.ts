import { resolve } from "node:path";
import { expect, goStep, openCaseWithConsent, test } from "./fixtures";

test("PostgreSQL workspace: evidence, history, alerts, scenario comparison and handover", async ({ page, apiLog }) => {
  test.skip(process.env.E2E_WORKSPACE_SHARED !== "1", "Start the shared PostgreSQL sandbox for this journey.");
  const directory = process.env.E2E_WORKSPACE_SCREENSHOTS;
  const capture = async (name: string) => {
    if (directory) await page.screenshot({ path: resolve(directory, name + ".png"), animations: "disabled" });
  };
  const nav = (label: string) => page.getByRole("navigation").getByRole("button", { name: label, exact: true });
  await openCaseWithConsent(page, "SME0009");
  await goStep(page, "Dự báo dòng tiền");
  await page.getByText("Xem cách tính nhu cầu vốn", { exact: true }).click();
  const fundingEvidence = page.locator("details[open]").filter({ hasText: "Xem cách tính nhu cầu vốn" });
  await expect(fundingEvidence.getByText("Nhu cầu vốn 26 tuần", { exact: true })).toBeVisible();
  await capture("workspace-forecast");
  await goStep(page, "So sánh phương án");
  await page.getByRole("button", { name: "Xem cách tính P-MB-WC", exact: true }).click();
  let drawer = page.getByRole("dialog");
  await expect(drawer.getByText("124/365", { exact: false })).toBeVisible();
  await capture("workspace-evidence");
  await drawer.getByRole("button", { name: "Đóng", exact: true }).click();

  await goStep(page, "Stress-test");
  for (const days of [14, 28]) {
    await page.getByRole("button", { name: `+${days} ngày`, exact: true }).click();
    const summary = page.locator("details").filter({ has: page.getByText("Kịch bản đã lưu & so sánh", { exact: true }) });
    if ((await summary.getAttribute("open")) === null) await summary.locator("summary").click();
    await summary.getByRole("button", { name: `Lưu kịch bản +${days} ngày`, exact: true }).click();
    await expect(summary.getByRole("checkbox", { checked: true })).toHaveCount(days === 14 ? 1 : 2);
  }
  await expect(page.getByRole("columnheader", { name: /\+14 ngày/ })).toBeVisible();
  await capture("workspace-scenarios");
  await page.getByRole("button", { name: /Chuyển duyệt kịch bản \+28 ngày/ }).click();
  await page.getByRole("button", { name: "Tạo phiên review" }).click();
  const paper = page.locator(".review-paper");
  await expect(paper.getByText("Revision 1")).toBeVisible();
  const currentId = ((await paper.locator(".eyebrow").first().textContent()) ?? "").replace(/^Phiên\s+/i, "");
  await page.getByRole("button", { name: "Gửi duyệt" }).click();
  const confirm = page.getByRole("group", { name: "Xác nhận trước khi phê duyệt" }).getByRole("checkbox");
  for (let i = 0; i < 3; i++) await confirm.nth(i).check();
  await page.getByRole("button", { name: "Phê duyệt", exact: true }).click();
  await page.getByRole("button", { name: "Xem bản tư vấn khách hàng", exact: true }).click();
  await page.getByRole("button", { name: "Chốt bản tư vấn", exact: true }).click();
  await expect(paper.locator('.badge[title="published"]')).toBeVisible();
  await capture("workspace-advisory");
  await page.getByPlaceholder("Ghi chú gửi kèm bản tư vấn cho khách hàng").fill("Cần xác minh lại lịch thu");
  await page.getByRole("button", { name: "Lưu chỉnh sửa", exact: true }).click();
  await expect(paper.getByText("Revision 2")).toBeVisible();
  await nav("Lịch sử tư vấn").click();
  for (const revision of [1, 2]) await page.getByRole("checkbox", { name: `So sánh ${currentId}@${revision}`, exact: true }).check();
  await expect(page.getByRole("heading", { name: "So sánh hai phiên bản" })).toBeVisible();
  await capture("workspace-history");
  await page.getByRole("button", { name: `Chi tiết ${currentId}@1` }).click();
  drawer = page.getByRole("dialog");
  await drawer.getByRole("button", { name: "Mở bản đã chốt", exact: true }).click();
  await expect(drawer.getByRole("heading", { name: /Bản tư vấn đã chốt/ })).toBeVisible();
  await drawer.getByRole("button", { name: "Đóng", exact: true }).click();

  await nav("Cảnh báo thay đổi").click();
  await page.getByRole("button", { name: "Mô phỏng sự kiện", exact: true }).click();
  drawer = page.getByRole("dialog");
  await drawer.getByLabel("Sự kiện").selectOption("unexpected_expense");
  await drawer.getByLabel("Số tiền chi thêm (đ)").fill("900000000");
  await drawer.getByRole("button", { name: "Chạy mô phỏng", exact: true }).click();
  await expect(drawer.getByText("Sau mô phỏng", { exact: true })).toBeVisible();
  await capture("workspace-alert");
  await drawer.getByRole("button", { name: "Đóng", exact: true }).click();

  await nav("Bàn giao hồ sơ").click();
  await page.getByRole("button", { name: "Tạo ghi chú bàn giao", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Tạo ghi chú bàn giao", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Cảnh báo/ }).last()).toBeVisible();
  await capture("workspace-handover");
  await nav("Danh mục doanh nghiệp").click();
  await expect(page.getByRole("row", { name: /^SME0009/ })).toContainText("cảnh báo");
  await capture("workspace-portfolio");
  expect(apiLog.serverErrors).toEqual([]);
});
