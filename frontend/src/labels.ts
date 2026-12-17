/** Vietnamese, user-facing labels for the machine codes returned by the API. */

export type Tone = "ok" | "info" | "warn" | "danger" | "neutral";

export interface LabelDef {
  label: string;
  tone: Tone;
}

export const DECISION: Record<string, LabelDef> = {
  no_action: { label: "Không cần vay thêm", tone: "ok" },
  monitor_buffer: { label: "Theo dõi vùng đệm an toàn", tone: "info" },
  conditional_financing: { label: "Tài trợ có điều kiện", tone: "ok" },
  partial_financing: { label: "Tài trợ một phần", tone: "warn" },
  defer_and_restructure: { label: "Hoãn vay, tái cấu trúc dòng tiền", tone: "warn" },
  no_feasible_credit: { label: "Chưa có phương án tín dụng khả thi", tone: "danger" },
  do_not_borrow_structural: { label: "Không nên vay (lỗ cơ cấu)", tone: "danger" },
};

export const REVIEW_STATUS: Record<string, LabelDef> = {
  draft: { label: "Bản nháp", tone: "neutral" },
  in_review: { label: "Đang chờ duyệt", tone: "warn" },
  returned: { label: "Bị trả lại", tone: "danger" },
  approved: { label: "Đã duyệt", tone: "ok" },
  published: { label: "Đã gửi khách hàng", tone: "info" },
};

export const AUDIT_ACTION: Record<string, string> = {
  create: "Tạo phiên",
  created: "Tạo phiên",
  submit: "Gửi duyệt",
  edit: "Chỉnh sửa",
  scenario_change: "Đổi kịch bản",
  return: "Trả lại",
  approve: "Phê duyệt",
  publish: "Gửi khách hàng",
};

export const ADJUSTMENT: Record<string, LabelDef> = {
  giu_nguyen: { label: "Giữ nguyên", tone: "ok" },
  giam_so_tien_vay: { label: "Giảm số tiền vay", tone: "warn" },
  rut_ngan_ky_han: { label: "Rút ngắn kỳ hạn", tone: "warn" },
  yeu_cau_dat_coc: { label: "Yêu cầu đặt cọc", tone: "warn" },
  khong_nen_vay: { label: "Không nên vay", tone: "danger" },
};

export const LEVER: Record<string, string> = {
  thu_som_cong_no: "Thu sớm công nợ",
  dan_no_ncc: "Giãn nợ nhà cung cấp",
  von_chu: "Bổ sung vốn chủ",
};

export const IMPACT: Record<string, LabelDef> = {
  delayed: { label: "Bị chậm", tone: "warn" },
  dropped: { label: "Rơi khỏi kỳ", tone: "danger" },
  retained: { label: "Giữ nguyên", tone: "ok" },
  added: { label: "Bổ sung", tone: "info" },
};

export const SEVERITY: Record<string, LabelDef> = {
  critical: { label: "Nghiêm trọng", tone: "danger" },
  warning: { label: "Cảnh báo", tone: "warn" },
  info: { label: "Thông tin", tone: "info" },
};

export const COVERAGE_BAND: Record<string, LabelDef> = {
  shortlist: { label: "≥70% nhu cầu", tone: "ok" },
  partial: { label: "45–70% nhu cầu", tone: "warn" },
  insufficient: { label: "<45% nhu cầu", tone: "danger" },
  none: { label: "—", tone: "neutral" },
};

export const CHAT_ACTION: Record<string, string> = {
  stress_test: "Stress-test",
  explain: "Giải thích",
  optimize: "Tối ưu phi tín dụng",
  unknown: "Chưa nhận diện được yêu cầu",
};

export const SOURCE_KIND: Record<string, string> = {
  accounts_receivable: "Công nợ phải thu",
  sales_orders: "Đơn hàng",
};

export const SCOPE: Record<string, string> = {
  cic: "CIC (lịch sử tín dụng)",
  core_banking: "Core Banking (tài khoản, sao kê)",
  e_invoice: "Hóa đơn điện tử",
};

export function labelOf(map: Record<string, LabelDef>, key: string | null | undefined): LabelDef {
  if (!key) return { label: "—", tone: "neutral" };
  return map[key] ?? { label: key, tone: "neutral" };
}

export function textOf(map: Record<string, string>, key: string | null | undefined): string {
  if (!key) return "—";
  return map[key] ?? key;
}
