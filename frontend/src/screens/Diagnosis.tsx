import { useEffect, useState } from "react";
import { api, fmtDate, DiagnosisReport, OptimizeResponse } from "../api";
import { labelOf, SEVERITY } from "../labels";
import {
  EmptyState,
  ErrorNotice,
  LabelBadge,
  Metric,
  Money,
  ScreenHeader,
  Spinner,
  useRequestGuard,
} from "../components/ui";

interface Props {
  smeId: string;
  consented: boolean;
  onGoConsent: () => void;
}

export default function Diagnosis({ smeId, consented, onGoConsent }: Props) {
  const [report, setReport] = useState<DiagnosisReport | null>(null);
  const [optimized, setOptimized] = useState<OptimizeResponse | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [optimizing, setOptimizing] = useState(false);
  const guard = useRequestGuard();

  const run = async () => {
    const ticket = guard.next();
    setLoading(true);
    setOptimizing(false);
    setError(null);
    setOptimized(null);
    setSelected(new Set());
    try {
      const data = await api.diagnosis(smeId);
      if (guard.isCurrent(ticket)) setReport(data);
    } catch (e) {
      if (guard.isCurrent(ticket)) {
        setError(e);
        setReport(null);
      }
    } finally {
      if (guard.isCurrent(ticket)) setLoading(false);
    }
  };

  useEffect(() => {
    guard.cancel();
    setReport(null);
    setOptimized(null);
    setSelected(new Set());
    setError(null);
    setLoading(false);
    setOptimizing(false);
    if (consented) void run();
  }, [smeId, consented]);

  const runOptimize = async () => {
    if (!report) return;
    const ticket = guard.next();
    setOptimizing(true);
    setError(null);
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
      const data = await api.optimize(smeId, levers);
      if (guard.isCurrent(ticket)) setOptimized(data);
    } catch (e) {
      if (guard.isCurrent(ticket)) setError(e);
    } finally {
      if (guard.isCurrent(ticket)) setOptimizing(false);
    }
  };

  const toggle = (i: number, checked: boolean) => {
    const next = new Set(selected);
    if (checked) next.add(i);
    else next.delete(i);
    setSelected(next);
    setOptimized(null);
  };

  const matched = report?.pain_codes.filter((p) => p.matched) ?? [];

  return (
    <section className="screen">
      <ScreenHeader
        step={3}
        title="Chẩn đoán nguyên nhân & giải pháp phi tín dụng"
        description="Xác định vì sao thiếu vốn và thử các cách giảm nhu cầu vay trước khi đề xuất khoản vay."
        actions={
          <button type="button" onClick={() => void run()} disabled={loading || optimizing}>
            {loading ? <Spinner label="Đang phân tích..." /> : report ? "Chẩn đoán lại" : "Chẩn đoán"}
          </button>
        }
      />
      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}
      {!report && !loading && error === null && (
        <EmptyState title="Chưa có kết quả chẩn đoán">
          Nhấn <strong>Chẩn đoán</strong> để phân tích hồ sơ {smeId}.
        </EmptyState>
      )}
      {loading && !report && <div className="skeleton" />}
      {report && (
        <>
          <div className="metrics">
            <Metric
              label="Nhu cầu vốn hiện tại (26 tuần)"
              value={<Money value={report.funding_need_26w_vnd} />}
              tone={report.funding_need_26w_vnd > 0 ? "warn" : "ok"}
            />
            {report.payroll_urgency && (
              <Metric
                label="Kỳ trả lương tới"
                value={`${report.payroll_urgency.days_until} ngày nữa`}
                hint={
                  <>
                    <Money value={report.payroll_urgency.amount_vnd} /> vào{" "}
                    {fmtDate(report.payroll_urgency.payroll_date)}
                    {report.payroll_urgency.urgent && " · Khẩn (≤4 ngày)"}
                  </>
                }
                tone={report.payroll_urgency.urgent ? "danger" : "neutral"}
              />
            )}
            {report.anchor_buyers > 0 && (
              <Metric
                label="Khách hàng lớn (anchor buyer)"
                value={report.anchor_buyers}
                hint="Có thể dùng bao thanh toán / tài trợ chuỗi (SCF)"
                tone="info"
              />
            )}
            {optimized && (
              <Metric
                label="Sau giải pháp phi tín dụng"
                value={<Money value={optimized.funding_need_after_26w_vnd} />}
                hint={
                  <>
                    Giảm <Money value={optimized.reduction_vnd} />
                  </>
                }
                tone="ok"
              />
            )}
          </div>

          <div className="card">
            <div className="card-head">
              <h3>Nhãn nguyên nhân chuẩn P01–P16</h3>
              <span className="muted small">
                {matched.length}/{report.pain_codes.length} nhãn khớp
              </span>
            </div>
            <div className="pain-grid">
              {report.pain_codes.map((p) => (
                <span
                  key={p.code}
                  className={`pain-chip ${p.matched ? p.severity : "off"}`}
                  title={p.matched ? `${p.name}: ${p.detail}` : `${p.name} (không khớp)`}
                >
                  {p.code}
                </span>
              ))}
            </div>
            {matched.length > 0 ? (
              <ul className="item-list">
                {matched.map((p) => (
                  <li key={p.code}>
                    <span className={`code-tag ${p.severity}`}>{p.code}</span>
                    <div>
                      <strong>{p.name}</strong>
                      {p.detail && <div className="muted small">{p.detail}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">Không có nhãn nguyên nhân nào khớp.</p>
            )}
          </div>

          <div className="card">
            <h3>Nguyên nhân phát hiện</h3>
            {report.findings.length === 0 ? (
              <p className="muted">Không phát hiện bất thường nổi bật.</p>
            ) : (
              <ul className="item-list">
                {report.findings.map((f) => (
                  <li key={f.code} className={`finding ${f.severity}`}>
                    <LabelBadge def={labelOf(SEVERITY, f.severity)} code={f.severity} />
                    <div>
                      <strong>{f.title}</strong>
                      <div className="muted small">{f.detail}</div>
                    </div>
                    {f.amount_vnd > 0 && (
                      <span className="item-amount">
                        <Money value={f.amount_vnd} />
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="card">
            <div className="card-head">
              <h3>Giải pháp phi tín dụng</h3>
              <span className="muted small">Chọn một hoặc nhiều giải pháp để mô phỏng</span>
            </div>
            {report.levers.length === 0 ? (
              <p className="muted">Không có giải pháp phi tín dụng phù hợp cho hồ sơ này.</p>
            ) : (
              <div className="lever-list">
                {report.levers.map((lev, i) => (
                  <label key={lev.lever} className={`lever ${selected.has(i) ? "selected" : ""}`}>
                    <input
                      type="checkbox"
                      checked={selected.has(i)}
                      onChange={(e) => toggle(i, e.target.checked)}
                    />
                    <span className="lever-body">
                      <strong>{lev.title}</strong>
                      <span className="muted small">{lev.description}</span>
                    </span>
                    <span className="item-amount">
                      tối đa <Money value={lev.potential_amount_vnd} />
                    </span>
                  </label>
                ))}
              </div>
            )}
            <div className="actions">
              <button
                type="button"
                onClick={() => void runOptimize()}
                disabled={loading || optimizing || selected.size === 0}
              >
                {optimizing ? (
                  <Spinner label="Đang mô phỏng..." />
                ) : selected.size === 0 ? (
                  "Chọn giải pháp để mô phỏng"
                ) : (
                  `Mô phỏng ${selected.size} giải pháp đã chọn`
                )}
              </button>
            </div>
            {optimized && (
              <div className="result-box">
                <div className="compare">
                  <div>
                    <span className="muted small">Trước</span>
                    <strong>
                      <Money value={optimized.funding_need_before_26w_vnd} />
                    </strong>
                  </div>
                  <span className="arrow" aria-hidden="true">
                    →
                  </span>
                  <div>
                    <span className="muted small">Sau</span>
                    <strong className="text-ok">
                      <Money value={optimized.funding_need_after_26w_vnd} />
                    </strong>
                  </div>
                </div>
                <ul className="bullet-list">
                  {optimized.applied_levers.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
