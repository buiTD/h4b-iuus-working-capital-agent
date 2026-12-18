import { DecisionBranch } from "../api";

const BRANCH_STYLE: Record<string, string> = {
  "1": "branch-ok",
  "2": "branch-info",
  "3": "branch-warn",
  "4a": "branch-bad",
  "4b": "branch-orange",
};

export default function DecisionBanner({ branch }: { branch: DecisionBranch }) {
  return (
    <div className={`decision-banner ${BRANCH_STYLE[branch.branch] ?? ""}`}>
      <div className="decision-head">
        <span className="branch-pill">Nhánh {branch.branch}</span>
        <h3>{branch.name}</h3>
        {branch.monitoring_only && <span className="badge info">Chỉ theo dõi</span>}
        {branch.subgroup === "dip_deeper" && <span className="badge warn">Tụt sâu nửa sau</span>}
        {branch.subgroup === "recover_slowly" && <span className="badge info">Phục hồi chậm</span>}
      </div>
      <dl className="decision-grid">
        <div>
          <dt>Điều kiện dữ liệu</dt>
          <dd>{branch.condition}</dd>
        </div>
        <div>
          <dt>Hành động bắt buộc</dt>
          <dd>{branch.action}</dd>
        </div>
        <div>
          <dt>Định hướng kỳ hạn</dt>
          <dd>
            {branch.tenor_guidance}
            {branch.tenor_band_days &&
              ` (dải ${branch.tenor_band_days[0]}–${branch.tenor_band_days[1]} ngày)`}
          </dd>
        </div>
      </dl>
      <p className="decision-evidence">
        Bằng chứng: 120 / 968 (71,7%; trung vị 49 ngày, p90 75) / 262 (25 lỗ cơ cấu + 208 hồi phục chậm + 29 đáy sâu hơn). Nguồn: BRD §8.2, F7.
      </p>
    </div>
  );
}
