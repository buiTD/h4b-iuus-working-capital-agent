import { DecisionBranch } from "../api";

const GUIDANCE = {
  "1": {
    style: "branch-ok", title: "Chưa cần vay",
    why: "Số dư dự kiến đủ duy trì khoản dự phòng trong 26 tuần.",
    action: "Theo dõi dòng tiền định kỳ.",
    tenor: "Chưa cần chọn kỳ hạn.",
  },
  "2": {
    style: "branch-info", title: "Cần vốn sau tuần 13",
    why: "Nhu cầu vốn xuất hiện trong nửa sau của kỳ dự báo.",
    action: "Chuẩn bị hồ sơ trước khi thiếu tiền để tránh trả lãi sớm.",
    tenor: "Chọn kỳ hạn theo thời điểm thiếu tiền và ngày dự kiến thu.",
  },
  "3": {
    style: "branch-warn", title: "Thiếu vốn ngắn hạn",
    why: "Dòng tiền dự kiến phục hồi trong tuần 14–26.",
    action: "Thử thu tiền sớm hoặc dời khoản chi trước khi cân nhắc vay.",
    tenor: "Chọn kỳ hạn ngắn khớp ngày dự kiến thu tiền.",
  },
  "4a": {
    style: "branch-bad", title: "Ưu tiên xử lý lỗ vận hành",
    why: "Dòng tiền thiếu kéo dài và hoạt động kinh doanh đang lỗ.",
    action: "Rà soát chi phí, giá bán và khả năng bổ sung vốn chủ.",
    tenor: "Tạm hoãn tính khoản vay.",
  },
  "4b": {
    style: "branch-orange", title: "Nhu cầu vốn kéo dài",
    why: "Dòng tiền chưa duy trì được mức dự phòng trong tuần 14–26.",
    action: "Đối chiếu kỳ hạn với ngày thu tiền để giảm rủi ro phải vay lại.",
    tenor: "Cân nhắc khoản vốn lưu động trung hoặc dài hạn.",
  },
} satisfies Record<DecisionBranch["branch"], {
  style: string; title: string; why: string; action: string; tenor: string;
}>;

export default function DecisionBanner({ branch }: { branch: DecisionBranch }) {
  const guidance = GUIDANCE[branch.branch];
  const [minDays, maxDays] = branch.tenor_band_days ?? [];
  const term = branch.monitoring_only ? "Theo dõi hoặc cân nhắc hạn mức sẵn có khi cần."
    : minDays !== undefined && maxDays !== undefined
      ? `${minDays}–${maxDays} ngày, theo chu kỳ thu tiền dự kiến.`
      : guidance.tenor;

  return (
    <div className={`decision-banner ${guidance.style}`}>
      <div className="decision-head">
        <h3>{branch.monitoring_only ? "Tiền vẫn dương, cần theo dõi" : guidance.title}</h3>
      </div>
      <dl className="decision-grid">
        <div>
          <dt>Vì sao</dt>
          <dd>{branch.monitoring_only ? "Số dư còn dương nhưng thấp hơn mức dự phòng." : guidance.why}</dd>
        </div>
        <div>
          <dt>RM nên làm gì</dt>
          <dd>{guidance.action}</dd>
        </div>
        <div>
          <dt>Định hướng kỳ hạn</dt>
          <dd><strong>{term}</strong></dd>
        </div>
      </dl>
    </div>
  );
}
