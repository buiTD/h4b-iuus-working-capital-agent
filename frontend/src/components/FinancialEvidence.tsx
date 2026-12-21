import { CashflowForecast, ProductOption, fmtPct, fmtVndFull } from "../api";
import { Money } from "./ui";

export function ForecastEvidence({ flow }: { flow: CashflowForecast }) {
  const calc = flow.calculation;
  const low = flow.weeks.find((week) => week.week === flow.lowest_week);
  if (!calc || !low) return null;
  return <details className="details card">
    <summary>Xem cách tính nhu cầu vốn</summary>
    <dl className="drawer-facts">
      <div><dt>Số dư thấp nhất</dt><dd><Money value={low.balance_vnd} /> ở tuần {low.week}</dd></div>
      <div><dt>Tiền vào và ra tuần này</dt><dd>{fmtVndFull(low.inflow_vnd)} vào · {fmtVndFull(low.outflow_vnd)} ra</dd></div>
      <div><dt>Vùng đệm an toàn</dt><dd>Chọn mức cao hơn giữa {fmtVndFull(calc.buffer_floor_vnd)} và {calc.buffer_days} ngày chi phí vận hành. Chi phí tháng là {fmtVndFull(calc.monthly_operating_expense_vnd)}, chia cho 30 ngày. Làm tròn theo {fmtVndFull(calc.buffer_rounding_vnd)}.</dd></div>
      <div><dt>Nhu cầu vốn 26 tuần</dt><dd>Lấy {fmtVndFull(flow.safety_buffer_vnd)} trừ số dư thấp nhất ({fmtVndFull(low.balance_vnd)}). Nếu dương, làm tròn lên theo {fmtVndFull(calc.funding_rounding_vnd)}. Kết quả {fmtVndFull(flow.funding_need_26w_vnd)}.</dd></div>
    </dl>
    <p className="muted small">Hồ sơ {flow.sme_id} · Dự báo tuần và chi phí vận hành trong dữ liệu BTC.</p>
  </details>;
}

const METRIC: Record<string, string> = { coverage: "Mức đáp ứng vốn", cost: "Chi phí", speed: "Tốc độ giải ngân", tenor: "Kỳ hạn" };

export function OptionEvidence({ option }: { option: ProductOption }) {
  const pricing = option.pricing_evidence;
  const score = option.score_evidence;
  return <div className="evidence-stack">
    <p>{option.ten_san_pham} · {option.ma_san_pham}</p>
    {pricing && <section>
      <h3>Chi phí ước tính</h3>
      <dl className="drawer-facts">
        <div><dt>Tiền lãi</dt><dd>{fmtVndFull(option.amount_vnd)} × {fmtPct(pricing.interest_rate_annual, 2)}/năm × ({pricing.calculation_days}/365) = {fmtVndFull(pricing.interest_vnd)}.</dd></div>
        <div><dt>Phí</dt><dd>{fmtPct(pricing.fee_rate, 2)} số tiền dự kiến · {fmtVndFull(pricing.fee_vnd)}.</dd></div>
        <div><dt>Tổng lãi và phí</dt><dd>{fmtVndFull(option.estimated_cost_vnd)}{pricing.uses_estimated_days ? " · Số ngày dùng vốn là giả định." : ""}</dd></div>
      </dl>
    </section>}
    {score && <section>
      <h3>Điểm tham khảo {score.total}/100</h3>
      <ul className="item-list compact">{score.components.map(({ metric, weight_percent, points }) =>
        <li key={metric}>{METRIC[metric] ?? metric} · {points.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} điểm / {weight_percent}</li>
      )}</ul>
      <p className="muted small">Cộng điểm thành phần, trừ {score.tenor_penalty_points} điểm kỳ hạn rồi làm tròn. Thứ tự ưu tiên còn xét khả năng đáp ứng và trả nợ.</p>
    </section>}
    <p className="muted small">Nguồn · Danh mục sản phẩm BTC, dự báo dòng tiền và lịch thu của hồ sơ.</p>
  </div>;
}
