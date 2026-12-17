import { useEffect, useState } from "react";
import { api, fmtDate, fmtVnd, CashflowForecast } from "../api";
import DecisionBanner from "../components/DecisionBanner";
import {
  EmptyState,
  ErrorNotice,
  Metric,
  Money,
  ScreenHeader,
  Spinner,
  useRequestGuard,
} from "../components/ui";

const C = {
  line: "#00843A",
  area: "#00B74F",
  negative: "#E5242B",
  buffer: "#F08C00",
  grid: "#E6EAF0",
  axis: "#6B7590",
  split: "#F0FAF4",
};

function Chart({ flow }: { flow: CashflowForecast }) {
  const W = 880;
  const H = 300;
  const L = 74;
  const R = 16;
  const T = 26;
  const B = 34;
  const values = flow.weeks.map((w) => w.balance_vnd);
  const all = [...values, flow.safety_buffer_vnd, 0];
  const rawMin = Math.min(...all);
  const rawMax = Math.max(...all);
  const pad = (rawMax - rawMin || 1) * 0.08;
  const min = rawMin - pad;
  const max = rawMax + pad;
  const span = max - min;
  const n = Math.max(flow.weeks.length - 1, 1);
  const x = (i: number) => L + (i * (W - L - R)) / n;
  const y = (v: number) => T + ((max - v) * (H - T - B)) / span;
  const baseY = y(Math.max(min, Math.min(0, max)));
  const points = values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const area = `${x(0)},${baseY} ${points} ${x(values.length - 1)},${baseY}`;
  const ticks = Array.from({ length: 5 }, (_, i) => rawMin + ((rawMax - rawMin) * i) / 4);
  const bufferY = y(flow.safety_buffer_vnd);
  const zeroY = y(0);
  const splitX = x(12.5);

  return (
    <figure className="chart-wrap">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="chart"
        role="img"
        aria-label={`Số dư dự báo 26 tuần, thấp nhất ${fmtVnd(flow.lowest_balance_vnd)} ở tuần ${flow.lowest_week}`}
      >
        <defs>
          <linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={C.area} stopOpacity="0.28" />
            <stop offset="100%" stopColor={C.area} stopOpacity="0.02" />
          </linearGradient>
        </defs>
        <rect x={L} y={T} width={splitX - L} height={H - T - B} fill={C.split} />
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={C.grid} />
            <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill={C.axis}>
              {fmtVnd(t)}
            </text>
          </g>
        ))}
        {flow.weeks.map((w, i) => (
          <text key={w.week} x={x(i)} y={H - 12} textAnchor="middle" fontSize="10" fill={C.axis}>
            {w.week}
          </text>
        ))}
        <text x={L} y={14} fontSize="11" fontWeight="600" fill="#00843A">
          13 tuần đầu
        </text>
        <text x={splitX + 6} y={14} fontSize="11" fill={C.axis}>
          Tuần 14–26
        </text>
        {min < 0 && max > 0 && (
          <line x1={L} y1={zeroY} x2={W - R} y2={zeroY} stroke={C.negative} strokeDasharray="4 4" />
        )}
        <line x1={L} y1={bufferY} x2={W - R} y2={bufferY} stroke={C.buffer} strokeDasharray="7 5" strokeWidth="1.5" />
        <polygon points={area} fill="url(#areaFill)" />
        <polyline points={points} fill="none" stroke={C.line} strokeWidth="2.5" strokeLinejoin="round" />
        {values.map((v, i) => (
          <circle
            key={i}
            cx={x(i)}
            cy={y(v)}
            r={v < 0 ? 4.5 : 3}
            fill={v < 0 ? C.negative : v < flow.safety_buffer_vnd ? C.buffer : C.line}
            stroke="#fff"
            strokeWidth="1.5"
          >
            <title>{`Tuần ${flow.weeks[i].week} (${fmtDate(flow.weeks[i].start)}–${fmtDate(flow.weeks[i].end)}): ${fmtVnd(v)}`}</title>
          </circle>
        ))}
      </svg>
      <figcaption className="legend">
        <span>
          <i className="lg-line" /> Số dư cuối tuần
        </span>
        <span>
          <i className="lg-dash buffer" /> Vùng đệm an toàn {fmtVnd(flow.safety_buffer_vnd)}
        </span>
        <span>
          <i className="lg-dot warn" /> Dưới vùng đệm
        </span>
        <span>
          <i className="lg-dot danger" /> Số dư âm
        </span>
        <span className="muted">Trục ngang: tuần thứ</span>
      </figcaption>
    </figure>
  );
}

interface Props {
  smeId: string;
  consented: boolean;
  onGoConsent: () => void;
}

export default function Forecast({ smeId, consented, onGoConsent }: Props) {
  const [flow, setFlow] = useState<CashflowForecast | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const guard = useRequestGuard();

  const run = async () => {
    const ticket = guard.next();
    setLoading(true);
    setError(null);
    try {
      const data = await api.forecast(smeId);
      if (guard.isCurrent(ticket)) setFlow(data);
    } catch (e) {
      if (guard.isCurrent(ticket)) {
        setError(e);
        setFlow(null);
      }
    } finally {
      if (guard.isCurrent(ticket)) setLoading(false);
    }
  };

  useEffect(() => {
    guard.cancel();
    setFlow(null);
    setError(null);
    setLoading(false);
    if (consented) void run();
  }, [smeId, consented]);

  const breaches = flow?.buffer_breach_weeks ?? [];

  return (
    <section className="screen">
      <ScreenHeader
        step={2}
        title="Dự báo dòng tiền 26 tuần"
        description="Số dư tiền tham chiếu theo tuần, nhu cầu vốn 13 và 26 tuần, so với vùng đệm an toàn."
        actions={
          <button type="button" onClick={() => void run()} disabled={loading}>
            {loading ? <Spinner label="Đang tính..." /> : flow ? "Tính lại" : "Chạy dự báo"}
          </button>
        }
      />
      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}
      {!flow && !loading && error === null && (
        <EmptyState title="Chưa có dự báo">
          Nhấn <strong>Chạy dự báo</strong> để tính dòng tiền cho {smeId}.
        </EmptyState>
      )}
      {loading && !flow && <div className="skeleton" />}
      {flow && (
        <>
          {flow.decision_branch && <DecisionBanner branch={flow.decision_branch} />}
          <div className="metrics">
            <Metric
              label="Nhu cầu vốn 13 tuần"
              value={<Money value={flow.funding_need_13w_vnd} />}
              tone={flow.funding_need_13w_vnd > 0 ? "warn" : "ok"}
            />
            <Metric
              label="Nhu cầu vốn 26 tuần"
              value={<Money value={flow.funding_need_26w_vnd} />}
              tone={flow.funding_need_26w_vnd > 0 ? "warn" : "ok"}
            />
            <Metric
              label="Số dư thấp nhất"
              value={<Money value={flow.lowest_balance_vnd} />}
              hint={`Tuần ${flow.lowest_week}`}
              tone={flow.lowest_balance_vnd < 0 ? "danger" : "neutral"}
            />
            <Metric
              label="Tuần âm đầu tiên"
              value={flow.first_negative_week ? `Tuần ${flow.first_negative_week}` : "Không có"}
              tone={flow.first_negative_week ? "danger" : "ok"}
            />
            <Metric
              label="Tuần dưới vùng đệm"
              value={breaches.length > 0 ? `${breaches.length} tuần` : "Không có"}
              hint={
                breaches.length > 0
                  ? `Tuần ${breaches.slice(0, 8).join(", ")}${breaches.length > 8 ? "…" : ""}`
                  : undefined
              }
              tone={breaches.length > 0 ? "warn" : "ok"}
            />
          </div>
          <div className="card">
            <div className="card-head">
              <h3>Diễn biến số dư</h3>
              <span className="muted small">
                Số dư đầu kỳ <Money value={flow.opening_balance_vnd} />
              </span>
            </div>
            <Chart flow={flow} />
          </div>
          <details className="details card">
            <summary>Bảng số liệu theo tuần</summary>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Tuần</th>
                    <th>Khoảng thời gian</th>
                    <th className="num">Tiền vào</th>
                    <th className="num">Tiền ra</th>
                    <th className="num">Số dư cuối tuần</th>
                  </tr>
                </thead>
                <tbody>
                  {flow.weeks.map((w) => (
                    <tr
                      key={w.week}
                      className={
                        w.balance_vnd < 0 ? "row-danger" : w.balance_vnd < flow.safety_buffer_vnd ? "row-warn" : ""
                      }
                    >
                      <td>{w.week}</td>
                      <td>
                        {fmtDate(w.start)} – {fmtDate(w.end)}
                      </td>
                      <td className="num">
                        <Money value={w.inflow_vnd} />
                      </td>
                      <td className="num">
                        <Money value={w.outflow_vnd} />
                      </td>
                      <td className="num strong">
                        <Money value={w.balance_vnd} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
