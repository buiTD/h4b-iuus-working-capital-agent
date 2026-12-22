import { expect, expectNoConsentError, goStep, openCaseWithConsent, test } from "./fixtures";

const assistant = (page: import("@playwright/test").Page) => page.getByRole("complementary", { name: "Trợ lý Stress-test" });

test.describe("Stress-test & chat với trợ lý AI (BR-06/07, UC-03)", () => {
  test("@responsive mở Stress-test là thấy trợ lý và chat được nhiều lượt", async ({ page }) => {
    await openCaseWithConsent(page, "SME0009");
    await goStep(page, "Stress-test");
    const panel = assistant(page);
    await expect(panel).toBeVisible();
    await expect(panel.getByTestId("copilot-mode")).toBeVisible();

    // Lượt 1: câu gợi ý → mô phỏng thật trên engine
    await panel.getByRole("button", { name: "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?" }).click();
    const first = panel.getByTestId("copilot-turn").nth(0);
    await expect(first.getByText(/Nếu hóa đơn .* về chậm 14 ngày, nhu cầu vốn/)).toBeVisible();
    await expect(first.getByText("Nhu cầu sau")).toBeVisible();

    // Lượt 2: hỏi tiếp bằng ô nhập (Enter để gửi), giữ cùng hóa đơn
    const box = panel.getByLabel("Câu hỏi cho trợ lý");
    await box.fill("Còn 21 ngày thì sao?");
    await box.press("Enter");
    const second = panel.getByTestId("copilot-turn").nth(1);
    await expect(second.getByText(/Nếu hóa đơn .* về chậm 21 ngày, nhu cầu vốn/)).toBeVisible();
    await expect(second.getByText(/Kịch bản trước chậm 14 ngày/)).toBeVisible();

    // Lượt 3: câu hỏi giải thích (không phải stress) vẫn có câu trả lời
    await box.fill("Phương án nào phù hợp nhất?");
    await panel.getByRole("button", { name: "Gửi câu hỏi" }).click();
    const third = panel.getByTestId("copilot-turn").nth(2);
    await expect(third.getByTestId("copilot-answer")).toContainText("đang xếp đầu");
    await expect(panel.getByTestId("copilot-turn")).toHaveCount(3);

    // Áp dụng kịch bản từ lượt 2 xuống màn hình chính
    await second.getByRole("button", { name: "Áp dụng kịch bản +21 ngày" }).click();
    await expect(page.getByRole("button", { name: /Chuyển duyệt kịch bản \+21 ngày/ })).toBeVisible();
    await expectNoConsentError(page);
  });

  test("đóng trợ lý thì có nút mở lại ngay trên màn hình", async ({ page }) => {
    await openCaseWithConsent(page, "SME1091");
    await goStep(page, "Stress-test");
    await assistant(page).getByRole("button", { name: "Đóng trợ lý" }).click();
    await expect(assistant(page)).toBeHidden();
    await page.getByRole("button", { name: "Chat với trợ lý AI" }).click();
    await expect(assistant(page)).toBeVisible();
    await assistant(page).getByLabel("Câu hỏi cho trợ lý").fill("xin chào");
    await assistant(page).getByLabel("Câu hỏi cho trợ lý").press("Enter");
    await expect(assistant(page).getByTestId("copilot-answer")).toContainText("Bạn có thể hỏi");
  });

  test("bộ kịch bản chuẩn +7/+14/+28 ngày và chọn thủ công", async ({ page }) => {
    await openCaseWithConsent(page, "SME0009");
    await goStep(page, "Stress-test");
    await expect(page.getByLabel("Khoản thu (hóa đơn)")).toBeVisible();
    await page.getByRole("button", { name: "Chạy +7 / +14 / +28 ngày" }).click();
    const rows = page.locator(".table").filter({ hasText: "Khuyến nghị khi chậm thu" }).locator("tbody tr");
    await expect(rows).toHaveCount(3);
    await page.getByRole("button", { name: "+28 ngày", exact: true }).click();
    await expect(page.getByRole("button", { name: /Chuyển duyệt kịch bản \+28 ngày/ })).toBeVisible();
  });
});
