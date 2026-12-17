import { useState } from "react";
import { api, fmtVnd, CashflowForecast } from "../api";
import DecisionBanner from "../components/DecisionBanner";

function Chart({ flow }: { flow: CashflowForecast }) {
  const W = 860;
  const H = 260;
  const PAD = 40;
  const values = flow.weeks.map((w) => w.balance_vnd);
  const all = [...values, flow.safety_buffer_vnd, 0];
  const min = Math.min(...all);
  const max = Math.max(...all);
  const span = max - min || 1;
  const x = (i: number) => PAD + (i * (W - 2 * PAD)) / (flow.weeks.length - 1);
  const y = (v: number) => H - PAD - ((v - min) * (H - 2 * PAD)) / span;
  const points = values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const bufferY = y(flow.safety_buffer_vnd);
  const zeroY = y(0);
  const splitX = x(12.5);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart">
      <line x1={PAD} y1={zeroY} x2={W - PAD} y2={zeroY} stroke="#c0392b" strokeDasharray="4" />
      <line
        x1={PAD}
        y1={bufferY}
        x2={W - PAD}
        y2={bufferY}
        stroke="#e67e22"
        strokeDasharray="6"
      />
      <text x={W - PAD} y={bufferY - 4} textAnchor="end" fontSize="11" fill="#e67e22">
        Safety Buffer {fmtVnd(flow.safety_buffer_vnd)}
      </text>
      <line x1={splitX} y1={10} x2={splitX} y2={H - PAD} stroke="#7f8c8d" strokeDasharray="3" />
      <text x={splitX - 6} y={18} textAnchor="end" fontSize="11" fill="#7f8c8d">
        13 tuần đầu
      </text>
      <text x={splitX + 6} y={18} fontSize="11" fill="#7f8c8d">
        Tuần 14–26
      </text>
      <polyline points={points} fill="none" stroke="#2c6fbb" strokeWidth="2" />
      {values.map((v, i) => (
        <circle key={i} cx={x(i)} cy={y(v)} r={v < 0 ? 4 : 2.5} fill={v < 0 ? "#c0392b" : "#2c6fbb"}>
          <title>{`Tuần ${i + 1}: ${fmtVnd(v)}`}</title>
        </circle>
      ))}
    </svg>
  );
}

export default function Forecast({ smeId }: { smeId: string }) {
  const [flow, setFlow] = useState<CashflowForecast | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const run = async () => {
    setLoading(true);
    setError("");
    try {
      setFlow(await api.forecast(smeId));
    } catch (e) {
      setError(String(e));
      setFlow(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <h2>Dự báo dòng tiền 26 tuần — Reference Cash Position B(k)</h2>
      <button onClick={run} disabled={loading}>
        {loading ? "Đang tính..." : `Chạy dự báo cho ${smeId}`}
      </button>
      {error && <p className="error">{error}</p>}
      {flow && (
        <>
          {flow.decision_branch && <DecisionBanner branch={flow.decision_branch} />}
          <div className="card-row">
            <div className="card">
              <h3>Nhu cầu 13 tuần đầu</h3>
              <p className="big">{fmtVnd(flow.funding_need_13w_vnd)}</p>
            </div>
            <div className="card">
              <h3>Nhu cầu 26 tuần</h3>
              <p className="big">{fmtVnd(flow.funding_need_26w_vnd)}</p>
            </div>
            <div className="card">
              <h3>Đáy số dư</h3>
              <p className="big">
                {fmtVnd(flow.lowest_balance_vnd)} (tuần {flow.lowest_week})
              </p>
            </div>
            <div className="card">
              <h3>Tuần âm đầu tiên</h3>
              <p className="big">{flow.first_negative_week ?? "Không có"}</p>
            </div>
            <div className="card">
              <h3>Tuần thủng buffer</h3>
              <p className="big">
                {flow.buffer_breach_weeks.length > 0
                  ? `${flow.buffer_breach_weeks.length} tuần`
                  : "Không có"}
              </p>
              {flow.buffer_breach_weeks.length > 0 && (
                <p>
                  {flow.buffer_breach_weeks.slice(0, 8).join(", ")}
                  {flow.buffer_breach_weeks.length > 8 && "…"}
                </p>
              )}
            </div>
          </div>
          <Chart flow={flow} />
        </>
      )}
    </section>
  );
}
