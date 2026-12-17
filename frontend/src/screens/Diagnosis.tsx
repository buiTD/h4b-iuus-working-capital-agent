import { useState } from "react";
import { api, fmtVnd, DiagnosisReport, OptimizeResponse } from "../api";

export default function Diagnosis({ smeId }: { smeId: string }) {
  const [report, setReport] = useState<DiagnosisReport | null>(null);
  const [optimized, setOptimized] = useState<OptimizeResponse | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const run = async () => {
    setLoading(true);
    setError("");
    setOptimized(null);
    try {
      setReport(await api.diagnosis(smeId));
    } catch (e) {
      setError(String(e));
      setReport(null);
    } finally {
      setLoading(false);
    }
  };

  const runOptimize = async () => {
    if (!report) return;
    setLoading(true);
    setError("");
    try {
      const levers = [...selected].map((i) => {
        const lev = report.levers[i];
        return {
          lever: lev.lever,
          invoice_ids: lev.params.invoice_ids ?? [],
          discount_pct: lev.params.discount_pct ?? 0.02,
          bill_ids: lev.params.bill_ids ?? [],
          extra_days: lev.params.extra_days ?? 14,
          amount_vnd: lev.params.amount_vnd ?? 0,
        };
      });
      setOptimized(await api.optimize(smeId, levers));
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <h2>Chẩn đoán nguyên nhân & Tối ưu phi tín dụng</h2>
      <button onClick={run} disabled={loading}>
        {loading ? "Đang phân tích..." : `Chẩn đoán ${smeId}`}
      </button>
      {error && <p className="error">{error}</p>}
      {report && (
        <>
          <div className="card-row">
            <div className="card">
              <h3>Nhu cầu vốn hiện tại (26 tuần)</h3>
              <p className="big">{fmtVnd(report.funding_need_26w_vnd)}</p>
            </div>
            {report.payroll_urgency && (
              <div className={`card ${report.payroll_urgency.urgent ? "highlight" : ""}`}>
                <h3>Lương sắp đến hạn</h3>
                <p className="big">{report.payroll_urgency.days_until} ngày</p>
                <p>
                  Trả lương {fmtVnd(report.payroll_urgency.amount_vnd)} vào{" "}
                  {report.payroll_urgency.payroll_date}
                  {report.payroll_urgency.urgent && " — KHẨN (≤4 ngày, không tự xoay được)"}
                </p>
              </div>
            )}
            {report.anchor_buyers > 0 && (
              <div className="card">
                <h3>Anchor buyer</h3>
                <p className="big">{report.anchor_buyers}</p>
                <p>Mở khả năng bao thanh toán / tài trợ chuỗi (SCF)</p>
              </div>
            )}
            {optimized && (
              <div className="card highlight">
                <h3>Sau tối ưu phi tín dụng</h3>
                <p className="big">{fmtVnd(optimized.funding_need_after_26w_vnd)}</p>
                <p>Giảm {fmtVnd(optimized.reduction_vnd)}</p>
              </div>
            )}
          </div>
          <h3>Nhãn nguyên nhân chuẩn P01–P16</h3>
          <div className="pain-grid">
            {report.pain_codes.map((p) => (
              <span
                key={p.code}
                className={`pain-chip ${p.matched ? p.severity : "off"}`}
                title={p.matched ? `${p.name} — ${p.detail}` : p.name}
              >
                {p.code}
              </span>
            ))}
          </div>
          <ul className="mono-list">
            {report.pain_codes
              .filter((p) => p.matched && p.detail)
              .map((p) => (
                <li key={p.code}>
                  [{p.code}] {p.name}: {p.detail}
                </li>
              ))}
          </ul>
          <h3>Nguyên nhân phát hiện</h3>
          <ul className="findings">
            {report.findings.map((f) => (
              <li key={f.code} className={`finding ${f.severity}`}>
                <strong>{f.title}</strong> — {f.detail}
              </li>
            ))}
            {report.findings.length === 0 && <li>Không phát hiện bất thường nổi bật.</li>}
          </ul>
          <h3>Đòn bẩy phi tín dụng (chọn để mô phỏng)</h3>
          {report.levers.map((lev, i) => (
            <label key={lev.lever} className="lever">
              <input
                type="checkbox"
                checked={selected.has(i)}
                onChange={(e) => {
                  const next = new Set(selected);
                  if (e.target.checked) next.add(i);
                  else next.delete(i);
                  setSelected(next);
                }}
              />
              <span>
                <strong>{lev.title}</strong> — {lev.description}
              </span>
            </label>
          ))}
          <button onClick={runOptimize} disabled={loading || selected.size === 0}>
            Mô phỏng {selected.size} đòn bẩy đã chọn
          </button>
          {optimized && (
            <ul className="mono-list">
              {optimized.applied_levers.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
