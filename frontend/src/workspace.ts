export const DEMO_PROFILES = [
  { id: "SME0009", name: "Tồn kho mùa cao điểm", initials: "TK", scope: "Market", type: "Doanh nghiệp", context: "Nhu cầu nhập hàng trong mùa cao điểm.", color: "mint" },
  { id: "SME1091", name: "Khoản phải thu lớn", initials: "PT", scope: "VPBank", type: "Doanh nghiệp", context: "Dòng tiền phụ thuộc vào các khoản phải thu.", color: "blue" },
  { id: "SME0007", name: "Chi phí vận hành", initials: "VH", scope: "Market", type: "Doanh nghiệp", context: "Cần đối chiếu biên lợi nhuận và chi phí.", color: "sand" },
  { id: "SME1305", name: "Hồ sơ hộ kinh doanh", initials: "HK", scope: "VPBank", type: "Hộ kinh doanh", context: "Cần rà soát chứng từ và dòng tiền.", color: "lilac" },
  { id: "SME1339", name: "Trả lương gấp", initials: "TL", scope: "VPBank", type: "Hộ kinh doanh", context: "Kỳ trả lương đến trước khi thu được nợ.", color: "mint" },
] as const;

export type WorkspaceTab = "portfolio" | "alerts" | "dashboard" | "diagnosis" | "forecast" |
  "options" | "stress" | "review" | "history" | "handover";

/** Tài khoản RM đang đăng nhập (mô phỏng — thay bằng phiên đăng nhập thật khi có). */
export const RM_ACCOUNT = {
  name: "Nguyễn Minh Anh",
  initials: "NA",
  code: "RM-0231",
  unit: "Khối SME · CN TP.HCM",
} as const;
