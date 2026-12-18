import { useId, useState } from "react";
import { CashflowForecast, fmtDate, fmtVnd } from "../api";
import { Money } from "./ui";

export default function CashflowChart({ baseline, simulated }: {
  baseline: CashflowForecast;
  simulated?: CashflowForecast;
}) {
  const [range, setRange] = useState<13 | 26>(26);
  const [selected, setSelected] = useState(baseline.lowest_week);
  const [hovered, setHovered] = useState<number | null>(null);
  const fillId = useId();
  const weeks = baseline.weeks.slice(0, range);
  const comparison = new Map(simulated?.weeks.map((week) => [week.week, week.balance_vnd]));
  const current = weeks.find((week) => week.week === (hovered ?? selected)) ?? weeks[0];
  if (!current) return <p className="muted">Chưa có số liệu theo tuần.</p>;

  const width = 800, height = 315, left = 68, right = 20, top = 17, bottom = 40;
  const plotW = width - left - right, plotH = height - top - bottom;
  const values = weeks.flatMap((week) => [week.balance_vnd, comparison.get(week.week) ?? week.balance_vnd]);
  const low = Math.min(0, ...values), high = Math.max(baseline.safety_buffer_vnd, ...values);
  const pad = Math.max(1, high - low) * 0.12;
  const min = low - pad, max = high + pad;
  const x = (index: number) => left + index * plotW / Math.max(weeks.length - 1, 1);
  const y = (amount: number) => top + (max - amount) / (max - min) * plotH;
  const points = weeks.map((week, index) => x(index) + "," + y(week.balance_vnd)).join(" ");
  const secondary = weeks.flatMap((week, index) => {
    const amount = comparison.get(week.week);
    return amount === undefined ? [] : [x(index) + "," + y(amount)];
  }).join(" ");
  const zeroY = y(0), bufferY = y(baseline.safety_buffer_vnd);
  const ticks = Array.from({ length: 5 }, (_, i) => min + (max - min) * (i + 0.5) / 5);
  const step = plotW / Math.max(weeks.length - 1, 1);
  const currentX = x(weeks.indexOf(current));
  const lowIndex = weeks.findIndex((week) => week.week === baseline.lowest_week);

  return (
    <figure className="interactive-chart">
      <div className="chart-controls">
        <div className="chart-legend-line">
          <span><i />{simulated ? "Kịch bản cơ sở" : "Số dư dự báo"}</span>
          {simulated && <span><i className="scenario-line" />Kịch bản mô phỏng</span>}
          <span><i className="buffer-line" />Vùng đệm an toàn</span>
          <span><i className="zero-line" />Mốc 0</span>
        </div>
        <div className="segmented" aria-label="Khoảng thời gian">
          {([13, 26] as const).map((period) => <button key={period} type="button" aria-pressed={range === period}
            onClick={() => { setRange(period); setHovered(null); }}>{period} tuần</button>)}
        </div>
      </div>
      <div className="chart-plot">
        <svg viewBox={"0 0 " + width + " " + height} role="img" aria-label="Biểu đồ số dư từng tuần và vùng đệm an toàn">
          <defs><linearGradient id={fillId} x2="0" y2="1"><stop stopColor="#00875A" stopOpacity=".21" /><stop offset="1" stopColor="#00875A" stopOpacity=".04" /></linearGradient></defs>
          <rect x={left} y={zeroY} width={plotW} height={top + plotH - zeroY} fill="#fff2f2" />
          <rect x={left} y={bufferY} width={plotW} height={Math.max(0, zeroY - bufferY)} fill="#fff4db" />
          {ticks.map((tick) => <g key={tick}>
            <line x1={left} x2={width - right} y1={y(tick)} y2={y(tick)} className="chart-gridline" />
            <text x={left - 9} y={y(tick) + 4} textAnchor="end">{fmtVnd(tick)}</text>
          </g>)}
          <polygon points={x(0) + "," + zeroY + " " + points + " " + x(weeks.length - 1) + "," + zeroY} fill={"url(#" + fillId + ")"} />
          <line x1={left} x2={width - right} y1={zeroY} y2={zeroY} stroke="#64748b" strokeWidth="1.15" />
          <line x1={left} x2={width - right} y1={bufferY} y2={bufferY} stroke="#c47a10" strokeWidth="1.5" strokeDasharray="6 5" />
          <polyline points={points} fill="none" stroke="#00875A" strokeWidth="3" strokeLinejoin="round" />
          {!!secondary && <polyline points={secondary} fill="none" stroke="#635BFF" strokeWidth="2.6" strokeDasharray="6 4" strokeLinejoin="round" />}
          {lowIndex >= 0 && baseline.lowest_balance_vnd < 0 && <circle cx={x(lowIndex)} cy={y(baseline.lowest_balance_vnd)} r="5" fill="#dc3545" stroke="white" strokeWidth="2" />}
          <line x1={currentX} x2={currentX} y1={top} y2={height - bottom} stroke="#64748b" strokeDasharray="3 4" />
          <circle cx={currentX} cy={y(current.balance_vnd)} r="5" fill="#00875A" stroke="#fff" strokeWidth="2" />
          {weeks.map((week, index) => (index === 0 || index === weeks.length - 1 || (index + 1) % (range === 26 ? 4 : 2) === 0) &&
            <text key={week.week} x={x(index)} y={height - 13} textAnchor="middle">T{week.week}</text>)}
          {weeks.map((week, index) => <rect key={week.week} x={x(index) - step / 2} y={top} width={step} height={plotH}
            fill="transparent" className="chart-touch" onPointerEnter={() => setHovered(week.week)} onPointerLeave={() => setHovered(null)}
            onClick={() => setSelected(week.week)} />)}
        </svg>
      </div>
      <figcaption className="chart-point">
        <label><span className="visually-hidden">Chọn tuần để xem dòng tiền</span><select aria-label="Tuần hiển thị" value={current.week} onChange={(event) => {
          setSelected(Number(event.target.value)); setHovered(null);
        }}>{weeks.map((week) => <option key={week.week} value={week.week}>Tuần {week.week}</option>)}</select></label>
        <div className="chart-date">{fmtDate(current.start)} – {fmtDate(current.end)}</div>
        <div><span>Tiền vào cơ sở</span><strong><Money value={current.inflow_vnd} /></strong></div>
        <div><span>Tiền ra cơ sở</span><strong><Money value={current.outflow_vnd} /></strong></div>
        <div><span>Số dư {simulated && "cơ sở"}</span><strong><Money value={current.balance_vnd} /></strong></div>
        {simulated && <div><span>Số dư mô phỏng</span><strong><Money value={comparison.get(current.week)} /></strong></div>}
      </figcaption>
    </figure>
  );
}
