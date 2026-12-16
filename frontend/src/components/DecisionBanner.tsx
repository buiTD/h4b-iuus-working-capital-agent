import { DecisionBranch } from "../api";

const BRANCH_STYLE: Record<string, string> = {
  "1": "branch-ok",
  "2": "branch-info",
  "3": "branch-warn",
  "4a": "branch-bad",
  "4b": "branch-info",
};

export default function DecisionBanner({ branch }: { branch: DecisionBranch }) {
  return (
    <div className={`decision-banner ${BRANCH_STYLE[branch.branch] ?? ""}`}>
      <h3>
        Nhánh quyết định {branch.branch} — {branch.name}
        {branch.monitoring_only && <span className="badge info">chỉ theo dõi</span>}
        {branch.subgroup === "dip_deeper" && (
          <span className="badge warn">tụt sâu nửa sau</span>
        )}
      </h3>
      <p>
        <strong>Điều kiện dữ liệu:</strong> {branch.condition}
      </p>
      <p>
        <strong>Hành động bắt buộc:</strong> {branch.action}
      </p>
      <p>
        <strong>Định hướng kỳ hạn:</strong> {branch.tenor_guidance}
        {branch.tenor_band_days &&
          ` (dải ${branch.tenor_band_days[0]}–${branch.tenor_band_days[1]} ngày)`}
      </p>
    </div>
  );
}
