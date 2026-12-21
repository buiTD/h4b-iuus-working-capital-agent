import { useEffect, useState } from "react";
import { api, fmtDate, CashflowForecast } from "../api";
import { ArrowRight, CircleHelp, TrendingUp, Wallet, TriangleAlert, CalendarDays } from "lucide-react";
import CashflowChart from "../components/CashflowChart";
import DecisionBanner from "../components/DecisionBanner";
import { ForecastEvidence } from "../components/FinancialEvidence";
import {
  EmptyState,
  ErrorNotice,
  Metric,
  Money,
  ScreenHeader,
  Spinner,
  useRequestGuard,
} from "../components/ui";

function BalanceTrend({ flow }: { flow: CashflowForecast }) {
  const values = [flow.opening_balance_vnd, ...flow.weeks.slice(0, 8).map((week) => week.balance_vnd)];
  const low = Math.min(...values);
  const span = Math.max(1, Math.max(...values) - low);
  const points = values.map((amount, index) => (2 + index * 6) + "," + (17 - (amount - low) / span * 14)).join(" ");
  return <svg className="kpi-trend" viewBox="0 0 52 20" aria-hidden="true">
    <polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" />
  </svg>;
}

interface Props {
  smeId: string;
  consented: boolean;
  onGoConsent: () => void;
  onDiagnosis: () => void;
  onComplete: () => void;
}

export default function Forecast({ smeId, consented, onGoConsent, onDiagnosis, onComplete }: Props) {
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
      if (guard.isCurrent(ticket)) { setFlow(data); onComplete(); }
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

  const lastBufferBreach = flow?.buffer_breach_weeks[flow.buffer_breach_weeks.length - 1];
  const recovery = lastBufferBreach === undefined ? undefined : flow?.weeks.find((week) => week.week > lastBufferBreach);

  return (
    <section className="screen">
      <ScreenHeader
        step={3}
        title="Dự báo dòng tiền 26 tuần"
        description="Xem khi nào doanh nghiệp bắt đầu thiếu tiền, thiếu bao nhiêu và khi nào có thể phục hồi."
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
          <div className="forecast-kpis">
            <div><div className="kpi-icons"><Wallet size={19} /><BalanceTrend flow={flow} /></div><Metric label="Tiền đầu kỳ" value={<Money value={flow.opening_balance_vnd} />} hint="Số dư khả dụng" /></div>
            <div><TriangleAlert size={19} /><Metric label="Thiếu hụt lớn nhất" value={<Money value={flow.factual_deficit_vnd} />} hint={flow.factual_deficit_vnd > 0 ? "Đáy ở tuần " + flow.lowest_week : "Số dư không âm"} tone={flow.factual_deficit_vnd > 0 ? "danger" : "ok"} /></div>
            <div><CalendarDays size={19} /><Metric label="Bắt đầu thiếu tiền" value={flow.first_negative_week ? "Tuần " + flow.first_negative_week : "Không có"} hint="Tuần đầu tiên số dư dưới 0" /></div>
            <div><TrendingUp size={19} /><Metric label="Phục hồi vùng đệm" value={recovery ? "Tuần " + recovery.week : lastBufferBreach ? "Chưa phục hồi" : "Luôn đủ đệm"} hint="Đủ đệm đến cuối kỳ dự báo" tone={recovery || !lastBufferBreach ? "ok" : "warn"} /></div>
          </div>
          <div className="card forecast-chart-card">
            <div className="card-head chart-title">
              <div><h3>Số dư tiền mặt theo tuần</h3><p className="muted">Chọn một tuần trên biểu đồ để xem dòng tiền vào và ra.</p></div>
              <details className="chart-help">
                <summary aria-label="Giải thích vùng đệm"><CircleHelp size={18} /></summary>
                <p>Thiếu hụt là số tiền cần để số dư về 0. Nhu cầu vốn tính thêm khoản dự phòng để doanh nghiệp tiếp tục chi trả.</p>
              </details>
            </div>
            <CashflowChart baseline={flow} />
            <div className="forecast-funding">
              <div><span>Nhu cầu vốn 13 tuần</span><strong><Money value={flow.funding_need_13w_vnd} /></strong></div>
              <div><span>Nhu cầu vốn 26 tuần</span><strong><Money value={flow.funding_need_26w_vnd} /></strong></div>
              <div><span>Vùng đệm an toàn</span><strong><Money value={flow.safety_buffer_vnd} /></strong></div>
            </div>
          </div>
          {flow.decision_branch && (
            <div className="forecast-insight">
              <DecisionBanner branch={flow.decision_branch} />
              <button type="button" className="btn-secondary" onClick={onDiagnosis}>Xem lại nguyên nhân <ArrowRight size={16} /></button>
            </div>
          )}
          <ForecastEvidence flow={flow} />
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
