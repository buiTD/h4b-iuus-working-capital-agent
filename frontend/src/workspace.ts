export const DEMO_PROFILES = [
  { id: "SME0009", name: "Tồn kho mùa cao điểm", initials: "TK", scope: "Market", type: "Doanh nghiệp", context: "Nhu cầu nhập hàng trong mùa cao điểm.", color: "mint" },
  { id: "SME1091", name: "Khoản phải thu lớn", initials: "PT", scope: "VPBank", type: "Doanh nghiệp", context: "Dòng tiền phụ thuộc vào các khoản phải thu.", color: "blue" },
  { id: "SME0007", name: "Chi phí vận hành", initials: "VH", scope: "Market", type: "Doanh nghiệp", context: "Cần đối chiếu biên lợi nhuận và chi phí.", color: "sand" },
  { id: "SME1305", name: "Hồ sơ hộ kinh doanh", initials: "HK", scope: "VPBank", type: "Hộ kinh doanh", context: "Cần rà soát chứng từ và dòng tiền.", color: "lilac" },
] as const;

export type WorkspaceTab = "dashboard" | "forecast" | "diagnosis" | "options" | "stress" | "review";
