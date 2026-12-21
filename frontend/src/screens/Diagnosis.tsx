import { useEffect, useState } from "react";
import { ArrowRight, ClipboardList, RotateCcw, SlidersHorizontal } from "lucide-react";
import { api, DiagnosisReport, Finding, fmtDate, Lever, OptimizeResponse, PainCode } from "../api";
import Drawer from "../components/Drawer";
import { EmptyState, ErrorNotice, LabelBadge, Metric, Money, Notice, ScreenHeader, Spinner, useRequestGuard } from "../components/ui";
import { SEVERITY, labelOf } from "../labels";

interface Props {
  smeId: string;
  consented: boolean;
  onGoConsent: () => void;
  onComplete: () => void;
  onCompare: (result: OptimizeResponse) => void;
}

type Evidence = { title: string; code: string; severity: "critical" | "warning" | "info"; detail: string; amount?: number; source: string };

function fromFinding(finding: Finding): Evidence {
  return { title: finding.title, code: finding.code, severity: finding.severity, detail: finding.detail,
    amount: finding.amount_vnd, source: "Kết quả chẩn đoán của engine" };
}

function fromPainCode(code: PainCode): Evidence {
  return { title: code.name, code: code.code, severity: code.severity, detail: code.detail,
    source: "Quy tắc phân loại P01–P16" };
}

function leverControl(lever: Lever) {
  switch (lever.lever) {
    case "thu_som_cong_no": return { label: "Chiết khấu (%)", min: 0, max: 20, step: 0.1, initial: (lever.params.discount_pct ?? 0.02) * 100 };
    case "dan_no_ncc": return { label: "Số ngày giãn nợ", min: 1, max: 90, step: 1, initial: lever.params.extra_days ?? 14 };
    case "von_chu": return { label: "Số tiền vốn chủ (VND)", min: 1, max: Math.max(1, lever.params.amount_vnd ?? lever.potential_amount_vnd), step: 1, initial: lever.params.amount_vnd ?? "" };
  }
}

export default function Diagnosis({ smeId, consented, onGoConsent, onComplete, onCompare }: Props) {
  const [report, setReport] = useState<DiagnosisReport | null>(null);
  const [optimized, setOptimized] = useState<OptimizeResponse | null>(null);
  const [selected, setSelected] = useState<Partial<Record<Lever["lever"], string>>>({});
  const [evidence, setEvidence] = useState<Evidence | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [optimizing, setOptimizing] = useState(false);
  const guard = useRequestGuard();

  const run = async () => {
    const ticket = guard.next();
    setLoading(true);
    setError(null);
    setOptimized(null);
    setSelected({});
    try {
      const value = await api.diagnosis(smeId);
      if (guard.isCurrent(ticket)) { setReport(value); onComplete(); }
    } catch (err) {
      if (guard.isCurrent(ticket)) { setError(err); setReport(null); }
    } finally {
      if (guard.isCurrent(ticket)) setLoading(false);
    }
  };

  useEffect(() => {
    if (consented) void run();
    return () => guard.cancel();
  }, [smeId, consented]);

  const selectedLevers = report?.levers.filter((lever) => selected[lever.lever] !== undefined) ?? [];
  const valid = selectedLevers.every((lever) => {
    const config = leverControl(lever);
    const value = Number(selected[lever.lever]);
    return selected[lever.lever] !== "" && Number.isFinite(value) && value >= config.min
      && (lever.lever === "von_chu" || value <= config.max)
      && (lever.lever === "thu_som_cong_no" || Number.isSafeInteger(value));
  });

  const simulate = async () => {
    if (!selectedLevers.length || !valid) return;
    const ticket = guard.next();
    setOptimizing(true);
    setError(null);
    setOptimized(null);
    try {
      const result = await api.optimize(smeId, selectedLevers.map(({ lever, params }) => {
        const value = Number(selected[lever]);
        if (lever === "thu_som_cong_no") return { lever, invoice_ids: params.invoice_ids ?? [], discount_pct: value / 100 };
        if (lever === "dan_no_ncc") return { lever, bill_ids: params.bill_ids ?? [], extra_days: value };
        return { lever, amount_vnd: value };
      }));
      if (guard.isCurrent(ticket)) setOptimized(result);
    } catch (err) {
      if (guard.isCurrent(ticket)) setError(err);
    } finally {
      if (guard.isCurrent(ticket)) setOptimizing(false);
    }
  };

  const changeInput = (lever: Lever["lever"], value?: string) => {
    setSelected({ ...selected, [lever]: value });
    setOptimized(null);
  };

  const findings = report?.findings ?? [];
  const lead = findings.find((finding) => finding.severity === "critical")
    ?? findings.find((finding) => finding.severity === "warning") ?? findings[0];
  const maximum = Math.max(1, optimized?.funding_need_before_26w_vnd ?? 0, optimized?.funding_need_after_26w_vnd ?? 0);
  const needDelta = optimized
    ? optimized.delta_vnd ?? (optimized.funding_need_after_26w_vnd - optimized.funding_need_before_26w_vnd)
    : 0;

  return (
    <section className="screen">
      <ScreenHeader step={2} title="Phân tích và tối ưu" description="Kiểm tra nguyên nhân thiếu vốn và thử các giải pháp phi tín dụng."
        actions={<button type="button" onClick={() => void run()} disabled={loading || optimizing}>{loading ? <Spinner label="Đang phân tích" /> : report ? "Chẩn đoán lại" : "Chẩn đoán"}</button>} />
      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}
      {loading && !report && <div className="skeleton" />}
      {!report && !loading && error === null && <EmptyState title="Chưa có kết quả chẩn đoán">Chạy chẩn đoán cho hồ sơ {smeId}.</EmptyState>}
      {report && <>
        <Notice tone={lead?.severity === "critical" ? "danger" : lead?.severity === "warning" ? "warn" : "info"}
          title={lead?.title ?? "Chưa ghi nhận nguyên nhân nổi bật"}
          action={lead && <button type="button" className="btn-secondary btn-sm" onClick={() => setEvidence(fromFinding(lead))}>Xem bằng chứng <ArrowRight size={15} /></button>}>
          {lead?.detail ?? "Xem số liệu của hồ sơ và các giải pháp engine xác định được."}
        </Notice>
        <div className="metrics">
          <Metric label="Nhu cầu vốn 26 tuần" value={<Money value={report.funding_need_26w_vnd} />} />
          <Metric label="Vùng đệm" value={<Money value={report.safety_buffer_vnd} />} />
          <Metric label="Khách hàng lớn" value={report.anchor_buyers} />
          {report.payroll_urgency && <Metric label="Kỳ trả lương" value={fmtDate(report.payroll_urgency.payroll_date)} tone={report.payroll_urgency.urgent ? "danger" : "neutral"} hint={<Money value={report.payroll_urgency.amount_vnd} />} />}
        </div>

        <div className="card">
          <div className="card-head"><h3>Nguyên nhân và bằng chứng</h3><ClipboardList size={19} /></div>
          <div className="evidence-grid">
            {report.pain_codes.filter((code) => code.matched).map((code) => (
              <button type="button" className="evidence-tile" key={code.code} onClick={() => setEvidence(fromPainCode(code))}>
                <span className="evidence-tile-meta"><span className="code-tag info">{code.code}</span><LabelBadge def={labelOf(SEVERITY, code.severity)} /></span>
                <strong>{code.name}</strong><span>Xem bằng chứng <ArrowRight size={14} /></span>
              </button>
            ))}
          </div>
          {report.pain_codes.every((code) => !code.matched) && <p className="muted">Không có mã nguyên nhân nào khớp.</p>}
          {findings.length > 0 && <details className="details"><summary>Chi tiết phát hiện của engine ({findings.length})</summary>
            <ul className="item-list">{findings.map((finding) => <li key={finding.code}>
              <strong>{finding.title}</strong>
              <button type="button" className="btn-secondary btn-sm" onClick={() => setEvidence(fromFinding(finding))}>Đối chiếu</button>
            </li>)}</ul>
          </details>}
        </div>

        <div className="card simulator">
          <div className="card-head"><div><h3>Mô phỏng phi tín dụng</h3><p className="muted">Chọn giả định rồi chạy lại bằng engine.</p></div><SlidersHorizontal size={19} /></div>
          <p className="rm-hint warn"><strong>Lưu ý quyền thương lượng:</strong> thu sớm công nợ hoặc giãn nợ NCC chỉ khả thi khi doanh nghiệp có quyền thương lượng. Bán cho nhà máy lớn hoặc lịch trả cố định thì thường không khả thi, nên RM cần xác nhận với buyer/NCC trước khi đưa vào kế hoạch.</p>
          <div className="simulator-grid">
            <div className="sim-controls">
              {report.levers.length === 0 && <p className="muted">Hồ sơ chưa có đòn bẩy phi tín dụng phù hợp.</p>}
              {report.levers.map((lever) => {
                const config = leverControl(lever);
                const value = selected[lever.lever];
                return <div className="sim-control" key={lever.lever}>
                  <label className="sim-toggle"><input type="checkbox" checked={value !== undefined} disabled={optimizing}
                    onChange={(event) => changeInput(lever.lever, event.target.checked ? String(config.initial) : undefined)} />
                    <span><strong>{lever.title}</strong><small>{lever.description}</small></span>
                  </label>
                  {value !== undefined && <div className="sim-inputs">
                    {/* Equity has no default: an empty input sits the slider at 0 (not at the
                        validation minimum of 1 VND) so it never suggests a value was chosen. */}
                    <input type="range" aria-label={config.label + " thanh trượt"}
                      min={lever.lever === "von_chu" ? 0 : config.min} max={config.max}
                      step={lever.lever === "von_chu" ? Math.max(1, Math.round(config.max / 1000)) : config.step}
                      value={value === "" ? (lever.lever === "von_chu" ? 0 : config.min) : Math.min(config.max, Math.max(config.min, Number(value) || 0))}
                      aria-valuetext={value === "" ? "Chưa nhập" : undefined}
                      className={value === "" ? "range-empty" : undefined}
                      disabled={optimizing} onChange={(event) => changeInput(lever.lever, event.target.value === "0" && lever.lever === "von_chu" ? "" : event.target.value)} />
                    <label className="field"><span>{config.label}</span><input type="number" min={config.min} max={lever.lever === "von_chu" ? undefined : config.max} step={config.step}
                      value={value} disabled={optimizing} onChange={(event) => changeInput(lever.lever, event.target.value)} /></label>
                  </div>}
                </div>;
              })}
              {selectedLevers.length > 0 && !valid && <p className="field-error">Kiểm tra lại giá trị và giới hạn của từng giả định.</p>}
              <div className="actions">
                <button type="button" onClick={() => void simulate()} disabled={optimizing || loading || !valid || !selectedLevers.length}>
                  {optimizing ? <Spinner label="Đang mô phỏng" /> : "Chạy mô phỏng"}
                </button>
                <button type="button" className="btn-secondary" disabled={optimizing || !selectedLevers.length} onClick={() => { setSelected({}); setOptimized(null); }}>
                  <RotateCcw size={14} /> Đặt lại
                </button>
              </div>
            </div>
            <div className="sim-results">
              <h4>Nhu cầu vốn trước và sau</h4>
              {optimized ? <>
                {[["Cơ sở", optimized.funding_need_before_26w_vnd], ["Mô phỏng", optimized.funding_need_after_26w_vnd]].map(([label, amount]) =>
                  <div className="sim-bar" key={label}><div><span>{label}</span><strong><Money value={Number(amount)} /></strong></div>
                    <span className={label === "Cơ sở" ? "sim-base" : "sim-after"} style={{ width: Number(amount) / maximum * 100 + "%" }} />
                  </div>)}
                <strong className={needDelta > 0 ? "text-danger" : needDelta < 0 ? "text-ok" : "muted"}>
                  {needDelta > 0 ? "Nhu cầu tăng" : needDelta < 0 ? "Nhu cầu giảm" : "Nhu cầu không đổi"}
                  {needDelta !== 0 && <> <Money value={Math.abs(needDelta)} /></>}
                </strong>
                <ul className="bullet-list">{optimized.applied_levers.map((detail, index) => <li key={index}>{detail}</li>)}</ul>
                <p className="muted small">Bạn có thể mang kết quả này sang màn so sánh để cân nhắc cần vay bao nhiêu.</p>
                <button type="button" className="btn-secondary" onClick={() => onCompare(optimized)}>
                  So sánh với phương án vay <ArrowRight size={16} />
                </button>
                {Boolean(optimized.payables_after_horizon?.length) &&
                  <Notice tone="warn" title="Còn khoản phải trả sau tuần 26">
                    <ul className="bullet-list">{optimized.payables_after_horizon?.map((bill) =>
                      <li key={bill.bill_id}>{bill.bill_id} còn <Money value={bill.amount_vnd} /> đến hạn {fmtDate(bill.revised_due_date)}</li>
                    )}</ul>
                  </Notice>}
                <p className="muted small">Kết quả mô phỏng theo giả định vừa chọn.</p>
              </> : <><p>Nhu cầu hiện tại <strong><Money value={report.funding_need_26w_vnd} /></strong></p>
                <p className="muted">Chạy mô phỏng để so sánh với kịch bản cơ sở.</p></>}
            </div>
          </div>
        </div>
      </>}
      {evidence && <Drawer title="Bằng chứng chẩn đoán" onClose={() => setEvidence(null)}>
        <div className="drawer-context"><ClipboardList size={21} /><div><strong>{evidence.title}</strong><p>{smeId}</p></div></div>
        <dl className="drawer-facts">
          <div><dt>Nguồn</dt><dd>{evidence.source}</dd></div>
          <div><dt>Mã đối chiếu</dt><dd><code>{evidence.code}</code></dd></div>
          <div><dt>Mức độ</dt><dd><LabelBadge def={labelOf(SEVERITY, evidence.severity)} /></dd></div>
          {!!evidence.amount && <div><dt>Giá trị ghi nhận</dt><dd><Money value={evidence.amount} /></dd></div>}
        </dl>
        <h3>Kết quả</h3><p>{evidence.detail || "Phản hồi hiện tại chưa có diễn giải chi tiết cho mã này."}</p>
      </Drawer>}
    </section>
  );
}
