import { Page } from "@playwright/test";
import { expect, expectNoConsentError, goStep, openCaseWithConsent, test } from "./fixtures";

/**
 * 5 tình huống demo theo BRD (mục 7 README): mỗi hồ sơ chạy đủ luồng
 * consent → chẩn đoán → dự báo → so sánh phương án → stress-test.
 */
const CASES = [
  { sme: "SME0009", decision: "Tài trợ có điều kiện", top: "P-MB-WC", note: "thi_truong, nhánh 4b" },
  { sme: "SME1091", decision: "Tài trợ có điều kiện", top: "P-VPB-FACT", note: "chi_vpbank, nhánh 3" },
  { sme: "SME0007", decision: "Không nên vay (lỗ cơ cấu)", top: null, note: "lỗ cơ cấu, nhánh 4a" },
  { sme: "SME1305", decision: "Hoãn vay, tái cấu trúc dòng tiền", top: null, note: "hộ kinh doanh, nhánh 4b" },
  { sme: "SME1339", decision: "Tài trợ có điều kiện", top: "P-VPB-OD-HDDT", note: "hộ kinh doanh thiếu BCTC" },
] as const;

async function evaluateOptions(page: Page) {
  await goStep(page, "So sánh phương án");
  const evaluate = page.getByRole("button", { name: "Đánh giá sản phẩm" });
  if (await evaluate.isVisible().catch(() => false)) await evaluate.click();
  await expect(page.getByRole("heading", { name: "Bảng xếp hạng phương án" }).or(page.getByText("Sản phẩm bị loại")).first()).toBeVisible();
}

for (const item of CASES) {
  test(`${item.sme} (${item.note}): luồng đầy đủ khớp BRD`, async ({ page }) => {
    await openCaseWithConsent(page, item.sme);

    // Bước 2: chẩn đoán P01–P16
    await expect(page.getByRole("heading", { name: "Nguyên nhân và bằng chứng" })).toBeVisible();
    await expect(page.locator(".evidence-tile").first()).toBeVisible();

    // Bước 3: dự báo 26 tuần
    await goStep(page, "Dự báo dòng tiền");
    await expect(page.getByRole("heading", { name: "Số dư tiền mặt theo tuần" })).toBeVisible();

    // Bước 4: quyết định + phương án dẫn đầu
    await evaluateOptions(page);
    await expect(page.getByText(item.decision).first()).toBeVisible();
    if (item.top) await expect(page.getByText(item.top).first()).toBeVisible();

    // Bước 5: stress-test preset chạy được trên nguồn trả
    await goStep(page, "Stress-test");
    await page.getByRole("button", { name: "+14 ngày", exact: true }).click();
    await expect(page.getByRole("button", { name: /Chuyển duyệt kịch bản \+14 ngày/ })).toBeVisible();
    await expectNoConsentError(page);
  });
}

test("SME1091: vốn chủ được xác nhận làm giảm nhu cầu vốn và chi phí bao thanh toán", async ({ page }) => {
  await openCaseWithConsent(page, "SME1091");
  await page.locator(".sim-control").filter({ hasText: /vốn chủ/i }).getByRole("checkbox").check();
  await page.getByRole("spinbutton", { name: "Số tiền vốn chủ (VND)" }).fill("500000000");
  await page.getByRole("button", { name: "Chạy mô phỏng", exact: true }).click();
  await page.getByRole("button", { name: "So sánh với phương án vay" }).click();
  const evaluated = page.waitForResponse((response) =>
    response.url().endsWith("/cashflow/evaluate/SME1091") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Áp dụng và tính lại phương án vay" }).click();
  const response = await evaluated;
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result.forecast.funding_need_26w_vnd).toBe(3_535_000_000);
  expect(result.top_option).toMatchObject({ ma_san_pham: "P-VPB-FACT", ready: true, amount_vnd: 3_535_000_000 });
  expect(result.top_option.estimated_cost_vnd).toBe(85_789_123);
  await expectNoConsentError(page);
});

test("SME0009: stress qua trợ lý → RM duyệt → xuất bản tư vấn, sửa sau khi gửi phải duyệt lại", async ({ page }) => {
  await openCaseWithConsent(page, "SME0009");
  await goStep(page, "Stress-test");
  const panel = page.getByRole("complementary", { name: "Trợ lý Stress-test" });
  await panel.getByRole("button", { name: "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?" }).click();
  await panel.getByRole("button", { name: "Áp dụng kịch bản +14 ngày" }).click();
  await page.getByRole("button", { name: /Chuyển duyệt kịch bản \+14 ngày/ }).click();

  await expect(page.locator(".workspace-breadcrumb strong")).toHaveText("RM duyệt");
  await expect(page.getByText("Kịch bản đã chọn")).toBeVisible();
  await page.getByRole("button", { name: "Tạo phiên review" }).click();
  const paper = page.locator(".review-paper");
  await expect(paper.locator('.badge[title="draft"]')).toBeVisible();
  await expect(paper.getByText(/AR-SME0009-\d+ \+14 ngày/)).toBeVisible();

  await page.getByRole("button", { name: "Gửi duyệt" }).click();
  await expect(paper.locator('.badge[title="in_review"]')).toBeVisible();
  const approve = page.getByRole("button", { name: "Phê duyệt" });
  const confirms = page.getByRole("group", { name: "Xác nhận trước khi phê duyệt" }).getByRole("checkbox");
  await expect(approve).toBeDisabled();
  await expect(confirms).toHaveCount(3);
  await confirms.nth(0).check();
  await confirms.nth(1).check();
  await expect(approve).toBeDisabled();
  await confirms.nth(2).check();
  await approve.click();
  await expect(paper.locator('.badge[title="approved"]')).toBeVisible();
  await expect(page.getByRole("button", { name: "Chốt bản tư vấn" })).toHaveCount(0);
  await page.getByRole("button", { name: "Xem bản tư vấn khách hàng" }).click();
  const advisory = page.locator(".card.advisory");
  await expect(advisory.getByText("Tổng chi phí ước tính")).toBeVisible();
  await expect(advisory.getByText("Dự kiến giải ngân")).toBeVisible();
  await expect(advisory.getByText("Dự kiến tất toán")).toBeVisible();
  await expect(advisory.getByText(/Dự kiến thu \d/).first()).toBeVisible();
  await advisory.getByRole("button", { name: "Chốt bản tư vấn" }).click();
  await expect(paper.locator('.badge[title="published"]')).toBeVisible();
  await expect(advisory.getByText("Bản tư vấn cho khách hàng")).toBeVisible();
  await expect(advisory.locator('.badge[title="published"]')).toBeVisible();
  await expect(advisory.getByText("Ghi chú của RM:")).toHaveCount(0);
  await expect(page.locator(".pipeline li.done")).toHaveCount(4);

  // Sửa sau khi đã gửi → revision mới, quay về bản nháp, khóa bản tư vấn hiện tại.
  await page.getByPlaceholder("Ghi chú gửi kèm bản tư vấn cho khách hàng").fill("Khách đề nghị giảm số tiền");
  await page.getByPlaceholder(/Hiện tại/).fill("5000000000");
  await page.getByRole("button", { name: "Lưu chỉnh sửa" }).click();
  await expect(paper.getByText("Revision 2")).toBeVisible();
  await expect(paper.locator('.badge[title="draft"]')).toBeVisible();
  await expect(page.getByRole("button", { name: "Xem bản tư vấn khách hàng" })).toBeDisabled();
  await expect(paper.getByText(/thấp hơn nhu cầu/)).toBeVisible();
  await page.getByRole("button", { name: "Xem bản đã chốt (1)" }).click();
  await expect(page.getByRole("heading", { name: /SME0009 · Rev 1/ })).toBeVisible();
  await page.getByRole("button", { name: "Gửi duyệt" }).click();
  await expect(confirms).toHaveCount(3);
  await expect(confirms.nth(0)).not.toBeChecked();
  await expect(approve).toBeDisabled();
  await expectNoConsentError(page);
});
