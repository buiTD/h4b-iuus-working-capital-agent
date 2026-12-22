import type { Page } from "@playwright/test";
import { expect, openCaseWithConsent, test } from "./fixtures";

const SME = "SME0009";
const fixturePassword = "workspace-ux-local-fixture";

async function signIn(page: Page, username: string) {
  const form = page.getByRole("button", { name: "Đăng nhập", exact: true });
  await expect(form).toBeEnabled();
  await page.getByLabel("Tên tài khoản").fill(username);
  await page.getByLabel("Mật khẩu").fill(fixturePassword);
  await form.click();
}

async function logout(page: Page) {
  await page.getByRole("button", { name: "Đăng xuất", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Đăng nhập IuuS" })).toBeVisible();
}

test("signed-in roles work end to end and use one login request", async ({ page, apiLog }) => {
  test.skip(process.env.E2E_WORKSPACE_ROLES !== "1", "Use the isolated role fixture database.");
  const nav = page.getByRole("navigation", { name: "Các bước tư vấn" });
  let identityRequests = 0;
  let portfolioRequests = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/v1/auth/me")) identityRequests++;
    if (request.url().includes("/api/v1/workspace/portfolio?")) portfolioRequests++;
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Đăng nhập IuuS" })).toBeVisible();
  identityRequests = 0;
  await signIn(page, "fixture_rm");
  await expect(page.getByRole("heading", { name: "Danh mục doanh nghiệp" })).toBeVisible();
  await expect(page.getByRole("table")).toBeVisible();
  expect(identityRequests).toBe(0);
  expect(portfolioRequests).toBe(1);

  await openCaseWithConsent(page, SME);
  await nav.getByRole("button", { name: "Gửi & chốt tư vấn" }).click();
  await page.getByRole("button", { name: "Tạo phiên review" }).click();
  await page.getByRole("button", { name: "Gửi duyệt" }).click();
  const paper = page.locator(".review-paper");
  await expect(paper.locator('.badge[title="in_review"]')).toBeVisible();
  const sessionId = (await paper.locator(".eyebrow").innerText()).trim().replace(/^Phiên\s+/i, "");
  await expect(page.getByRole("button", { name: "Phê duyệt", exact: true })).toBeHidden();

  await nav.getByRole("button", { name: "Cảnh báo thay đổi" }).click();
  await page.getByRole("button", { name: "Mô phỏng sự kiện" }).click();
  const form = page.getByRole("dialog");
  await form.getByLabel("Sự kiện").selectOption("unexpected_expense");
  await form.getByRole("button", { name: "Chạy mô phỏng" }).click();
  await expect(page.getByRole("dialog", { name: "Chi phí phát sinh" })).toBeVisible();
  await page.getByRole("button", { name: "Đóng", exact: true }).click();

  let finishLogout!: () => void;
  const release = new Promise<void>((resolve) => { finishLogout = resolve; });
  await page.route("**/api/v1/auth/session", async (route) => {
    if (route.request().method() === "DELETE") await release;
    await route.continue();
  });
  try {
    await logout(page);
    await expect(page.getByText("Đang kết thúc phiên…")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Cảnh báo thay đổi" })).toBeHidden();
  } finally { finishLogout(); }
  await expect(page.getByRole("button", { name: "Đăng nhập", exact: true })).toBeEnabled();
  await page.unroute("**/api/v1/auth/session");

  await signIn(page, "fixture_reviewer");
  await expect(page.getByRole("heading", { name: "Danh mục duyệt hồ sơ" })).toBeVisible();
  await page.getByRole("button", { name: `Xem phiên chờ duyệt ${SME}` }).click();
  await expect(page.getByRole("heading", { name: "Phiên chờ duyệt" })).toBeVisible();
  const sessionRow = page.getByRole("row").filter({ hasText: sessionId });
  await sessionRow.getByRole("button", { name: "Mở phiên duyệt" }).click();
  await expect(page.getByRole("button", { name: "Gửi duyệt", exact: true })).toBeHidden();
  await expect(page.getByRole("heading", { name: "Điều chỉnh phương án" })).toBeHidden();
  const approve = page.getByRole("button", { name: "Phê duyệt", exact: true });
  await expect(approve).toBeDisabled();
  const checks = page.getByRole("group", { name: "Xác nhận trước khi phê duyệt" }).getByRole("checkbox");
  await expect(checks).toHaveCount(3);
  for (const check of await checks.all()) await check.check();
  await approve.click();
  await expect(paper.locator('.badge[title="approved"]')).toBeVisible();
  await page.getByRole("button", { name: "Xem bản tư vấn khách hàng" }).click();
  await expect(page.getByText("Bản tư vấn cho khách hàng", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Chốt bản tư vấn", exact: true })).toBeHidden();
  await nav.getByRole("button", { name: "Cảnh báo thay đổi" }).click();
  await expect(page.getByRole("heading", { name: "Chi phí phát sinh" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Mô phỏng sự kiện" })).toBeHidden();
  await logout(page);

  await signIn(page, "fixture_rm");
  await expect(page.getByRole("heading", { name: "Danh mục doanh nghiệp" })).toBeVisible();
  await openCaseWithConsent(page, SME);
  await nav.getByRole("button", { name: "Lịch sử tư vấn" }).click();
  await sessionRow.getByRole("button", { name: `Chi tiết ${sessionId}@1` }).click();
  await page.getByRole("button", { name: "Mở phiên hiện tại" }).click();
  await page.getByRole("button", { name: "Xem bản tư vấn khách hàng" }).click();
  await page.getByRole("button", { name: "Chốt bản tư vấn" }).click();
  await expect(paper.locator('.badge[title="published"]')).toBeVisible();
  await logout(page);

  await signIn(page, "fixture_admin");
  await expect(page.getByRole("heading", { name: "Quản lý phân công" })).toBeVisible();
  await page.getByLabel("Tài khoản", { exact: true }).selectOption("fixture_reviewer");
  const reviewerRow = page.getByRole("row").filter({ hasText: "fixture_reviewer" });
  const alreadyAssigned = await reviewerRow.innerText();
  const newCase = ["SME0043", "SME0193", "SME1301"].find((id) => !alreadyAssigned.includes(id));
  if (!newCase) throw new Error("Reseed the fixture before repeating the assignment test.");
  await page.getByLabel("Mã doanh nghiệp", { exact: true }).fill(newCase);
  await page.getByRole("button", { name: "Lưu phân công" }).click();
  await expect(page.getByRole("status")).toContainText(`Đã phân công ${newCase} cho fixture_reviewer`);
  await page.getByRole("searchbox", { name: "Tìm tài khoản hoặc mã doanh nghiệp" }).fill(newCase);
  await expect(reviewerRow).toContainText(newCase);
  await page.setViewportSize({ width: 390, height: 780 });
  const directory = page.getByRole("region", { name: "Danh sách phân công" }).locator(".table-wrap");
  expect(await directory.evaluate((element) => element.scrollWidth)).toBeLessThanOrEqual(await directory.evaluate((element) => element.clientWidth));
  expect(apiLog.serverErrors).toEqual([]);
});
