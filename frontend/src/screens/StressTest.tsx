import { useEffect, useState } from "react";
import { ArrowRight, Sparkles } from "lucide-react";
import CashflowChart from "../components/CashflowChart";
import ScenarioComparison from "./ScenarioComparison";
import {
  api,
  fmtDate,
  fmtVnd,
  fmtVndFull,
  Analysis,
  CashflowForecast,
  NonCreditPlan,
  RepaymentBreakdown,
  SavedScenario,
  ScenarioTrace,
  StressPresetResult,
  StressResult,
  SuggestedScenario,
} from "../api";
import { ADJUSTMENT, CHAT_ACTION, DECISION, IMPACT, labelOf, LEVER, repaymentVerdict, textOf } from "../labels";
import {
  ErrorNotice,
  LabelBadge,
  Money,
  Notice,
  ScreenHeader,
  Spinner,
  useRequestGuard,
} from "../components/ui";

interface Props {
  smeId: string;
  fundingPlan: NonCreditPlan | null;
  active: boolean;
  consented: boolean;
  onGoConsent: () => void;
  copilotResult: StressResult | null;
  manualDraft: { invoiceId: string | null; days: number } | null;
  onReview: (result: StressResult) => void;
  canDraft: boolean;
  onSavedReview: (scenario: SavedScenario) => void;
  onScenarioViewed: (result: StressResult | null) => void;
  onComplete: () => void;
  copilotOpen?: boolean;
  onOpenCopilot?: () => void;
}

/** Signed delta; `higherIsBetter` decides whether an increase is shown as good or bad. */
function Delta({ value, higherIsBetter }: { value: number; higherIsBetter: boolean }) {
  if (!value) return <span className="muted">0</span>;
  const good = higherIsBetter ? value > 0 : value < 0;
  return (
    <span className={good ? "text-ok" : "text-danger"} title={fmtVndFull(value)}>
      {value > 0 ? "+" : ""}
      {fmtVnd(value)}
    </span>
  );
}

function Verdict({ result }: { result: StressResult }) {
  return <LabelBadge def={repaymentVerdict(result)} />;
}

function RepaymentTable({ result }: { result: StressResult }) {
  const plans = [result.baseline_repayment, result.original_under_stress, result.recalculated_repayment];
  if (result.mapping_status === "horizon_exceeded" || !plans.some(Boolean)) return null;
  const rows: [string, (plan: RepaymentBreakdown) => React.ReactNode][] = [
    ["Ngày giải ngân dự kiến", (plan) => fmtDate(plan.draw_date)],
    ["Ngày trả dự kiến", (plan) => fmtDate(plan.payoff_date)],
    ["Tuần tính đến ngày", (plan) => fmtDate(plan.week_end)],
    ["Số dư đầu tuần (chưa tính khoản vay)", (plan) => <Money value={plan.opening_balance_vnd} precision={3} />],
    ["Tổng thu dự kiến trong tuần", (plan) => <Money value={plan.inflow_vnd} precision={3} />],
    ["Tổng chi dự kiến trong tuần", (plan) => <Money value={plan.outflow_vnd} precision={3} />],
    ["Gốc vay", (plan) => <Money value={plan.principal_vnd} precision={3} />],
    ["Chi phí vay ước tính", (plan) => <Money value={plan.cost_vnd} precision={3} />],
    ["Số dư tính cả giải ngân, trước khi trả", (plan) => <Money value={plan.before_payment_vnd} precision={3} />],
    ["Số dư cuối tuần sau trả gốc và chi phí", (plan) => <Money value={plan.after_payment_vnd} precision={3} />],
    ["Số dư thấp nhất từ tuần trả đến hết dự báo", (plan) => <Money value={plan.lowest_after_payment_vnd} precision={3} />],
    ["Mức dự phòng mục tiêu", (plan) => <Money value={plan.safety_buffer_vnd} precision={3} />],
    ["Nhu cầu vốn chưa được khoản vay bù", (plan) => <Money value={plan.funding_gap_vnd} precision={3} />],
  ];
  return <details className="details">
    <summary>Đối chiếu tiền trả nợ theo tuần</summary>
    <p className="muted small">Bảng sử dụng tổng thu và tổng chi theo tuần của dự báo. Các khoản thu liệt kê bên dưới đã nằm trong dòng tiền. Cần xác minh thứ tự thu chi trong ngày trước khi tư vấn.</p>
    <div className="table-wrap"><table className="table">
      <thead><tr><th>Chỉ tiêu</th><th className="num">Thông thường</th><th className="num">Giữ khoản vay cũ khi chậm thu</th><th className="num">Tính lại khi chậm thu</th></tr></thead>
      <tbody>{rows.map(([label, format]) => <tr key={label}>
        <th scope="row">{label}</th>
        {plans.map((plan, index) => <td className="num" key={index}>{plan ? format(plan) : "—"}</td>)}
      </tr>)}</tbody>
    </table></div>
  </details>;
}

export default function StressTest({ smeId, fundingPlan, active, consented, onGoConsent, copilotResult, manualDraft, onReview, canDraft, onSavedReview, onScenarioViewed, onComplete, copilotOpen, onOpenCopilot }: Props) {
  const [candidates, setCandidates] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<SuggestedScenario[]>([]);
  const [traces, setTraces] = useState<ScenarioTrace[]>([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [days, setDays] = useState(14);
  const [result, setResult] = useState<StressResult | null>(null);
  const [presets, setPresets] = useState<StressPresetResult | null>(null);
  const [baseline, setBaseline] = useState<CashflowForecast | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState<"" | "manual" | "presets" | "candidates">("");
  const guard = useRequestGuard();
  const busy = loading !== "";

  const refreshContext = async (targetSme: string, ticket: number) => {
    try {
      const [suggestions, recentTraces] = await Promise.allSettled([
        fundingPlan ? Promise.resolve([]) : api.suggestedScenarios(targetSme),
        api.advisoryTraces(targetSme, 8),
      ]);
      if (!guard.isCurrent(ticket)) return;
      if (recentTraces.status === "fulfilled") setTraces(recentTraces.value);
      if (suggestions.status === "fulfilled") {
        setSuggested(suggestions.value);
      }
    } catch {
      // Silent auto-load: errors surface when the RM runs an action explicitly.
    }
  };

  useEffect(() => {
    setCandidates([]);
    setSuggested([]);
    setTraces([]);
    setInvoiceId("");
    setDays(14);
    setResult(null);
    setPresets(null);
    setError(null);
    setLoading("");
    return () => guard.cancel();
  }, [smeId, consented]);

  useEffect(() => {
    if (active && consented && candidates.length === 0 && error === null && !busy) {
      void loadCandidates();
    }
  }, [active, smeId, consented]);

  useEffect(() => { onScenarioViewed(consented ? result : null); }, [result, consented, onScenarioViewed]);

  useEffect(() => {
    if (!consented || fundingPlan) return;
    let active = true;
    void api.forecast(smeId).then((value) => {
      if (active) setBaseline(value);
    }).catch(() => {
      if (active) setBaseline(null);
    });
    return () => { active = false; };
  }, [smeId, consented, fundingPlan]);

  useEffect(() => {
    if (!copilotResult || !consented) return;
    if (loading === "manual" || loading === "presets") {
      guard.cancel();
      setLoading("");
    }
    const scenario = copilotResult.scenario;
    setCandidates((current) => Array.from(new Set([...current, scenario.invoice_id])));
    setInvoiceId(scenario.invoice_id);
    setDays(scenario.delay_days);
    setResult(copilotResult);
    setPresets(null);
    setError(null);
    onComplete();
  }, [copilotResult]);

  useEffect(() => {
    if (!manualDraft) return;
    if (manualDraft.invoiceId) {
      const id = manualDraft.invoiceId;
      setCandidates((current) => Array.from(new Set([...current, id])));
      setInvoiceId(id);
    }
    setDays(manualDraft.days);
    setResult(null);
    setPresets(null);
    setError(null);
  }, [manualDraft]);

  const loadCandidates = async () => {
    const ticket = guard.next();
    setError(null);
    setLoading("candidates");
    try {
      const analysis: Analysis = await api.analyze(smeId, fundingPlan);
      if (!guard.isCurrent(ticket)) return;
      if (fundingPlan) setBaseline(analysis.forecast);
      const ids = analysis.stress_candidates.map((c) => c.record_id);
      setCandidates(ids);
      setInvoiceId((current) => ids.includes(current) ? current : ids[0] ?? "");
      void refreshContext(smeId, ticket);
    } catch (e) {
      if (guard.isCurrent(ticket)) setError(e);
    } finally {
      if (guard.isCurrent(ticket)) setLoading("");
    }
  };

  const runManual = async (targetInvoice = invoiceId, targetDays = days) => {
    if (!targetInvoice) return;
    const ticket = guard.next();
    setLoading("manual");
    setError(null);
    setPresets(null);
    try {
      const data = await api.stressTest(smeId, targetInvoice, targetDays, fundingPlan);
      if (guard.isCurrent(ticket)) { setResult(data); onComplete(); }
    } catch (e) {
      if (guard.isCurrent(ticket)) {
        setError(e);
        setResult(null);
      }
    } finally {
      if (guard.isCurrent(ticket)) setLoading("");
    }
  };

  const runPresets = async () => {
    const ticket = guard.next();
    setLoading("presets");
    setError(null);
    try {
      const data = await api.stressPresets(smeId, invoiceId || undefined, fundingPlan);
      if (!guard.isCurrent(ticket)) return;
      setPresets(data);
      const selectedPreset = data.results.find((item) => item.scenario.delay_days === days) ?? data.results[0];
      setResult(selectedPreset ?? null);
      if (selectedPreset) { setDays(selectedPreset.scenario.delay_days); onComplete(); }
      if (data.invoice_id) setInvoiceId(data.invoice_id);
    } catch (e) {
      if (guard.isCurrent(ticket)) {
        setError(e);
        setPresets(null);
      }
    } finally {
      if (guard.isCurrent(ticket)) setLoading("");
    }
  };

  const comp = result?.comparison ?? null;

  return (
    <section className="screen">
      <ScreenHeader
        step={5}
        title="Stress-test nguồn trả nợ"
        description="Giả định một khoản thu về chậm để xem khả năng trả nợ và khuyến nghị thay đổi thế nào."
        actions={onOpenCopilot && consented && !copilotOpen ? (
          <button type="button" onClick={onOpenCopilot}><Sparkles size={16} /> Chat với trợ lý AI</button>
        ) : undefined}
      />
      {fundingPlan && <Notice tone="info" title="Stress-test theo phương án phi tín dụng đã chọn">
        Mức so sánh trước khi khoản thu về chậm đã tính các thay đổi được xác nhận.
      </Notice>}

      <div className="card">
        <div className="card-head">
          <h3>Kịch bản nguồn thu</h3>
          <button type="button" className="btn-secondary btn-sm" onClick={() => void loadCandidates()} disabled={busy || !consented}>
            {loading === "candidates" ? <Spinner label="Đang tải các khoản thu…" /> : "Tải lại khoản thu"}
          </button>
        </div>
        {candidates.length === 0 ? (
          <p className="muted">{consented ? "Chưa có khoản thu để chọn." : "Ghi nhận sự đồng ý của khách hàng để xem khoản thu."}</p>
        ) : (
          <div className="form-grid">
            <label className="field">
              <span>Khoản thu (hóa đơn)</span>
              <select value={invoiceId} onChange={(e) => { setInvoiceId(e.target.value); setResult(null); setPresets(null); }}>
                {candidates.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>
                Số ngày chậm: <strong>{days} ngày</strong>
              </span>
              <input
                type="range"
                min={1}
                max={28}
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              />
              <span className="range-scale">
                <span>1</span>
                <span>7</span>
                <span>14</span>
                <span>28</span>
              </span>
            </label>
            <div className="field field-actions">
              <button type="button" onClick={() => void runManual()} disabled={busy || !invoiceId}>
                {loading === "manual" ? <Spinner label="Đang chạy..." /> : "Chạy stress-test"}
              </button>
            </div>
          </div>
        )}
        <div className="stress-presets segmented" aria-label="Kịch bản nhanh">
          <button type="button" aria-pressed={!result} disabled={busy} onClick={() => setResult(null)}>Bình thường</button>
          {[7, 14, 28].map((delay) => <button key={delay} type="button" aria-pressed={result?.scenario.delay_days === delay}
            disabled={busy || !invoiceId} onClick={() => { setDays(delay); void runManual(invoiceId, delay); }}>+{delay} ngày</button>)}
        </div>
        {suggested.length > 0 && <details className="details">
          <summary>Kịch bản gợi ý theo hồ sơ</summary>
          <div className="actions">{suggested.map((item) => <button key={item.prompt} type="button" className="btn-secondary btn-sm" disabled={busy}
            onClick={() => { setInvoiceId(item.invoice_id); setDays(item.delay_days); void runManual(item.invoice_id, item.delay_days); }}>{item.label}</button>)}</div>
        </details>}
        <div className="divider" />
        <div className="inline-action">
          <div>
            <strong>Bộ kịch bản chuẩn</strong>
            <div className="muted small">Chạy lần lượt chậm 7, 14 và 28 ngày cho khoản thu lớn nhất (hoặc khoản đang chọn).</div>
          </div>
          <button type="button" className="btn-secondary" onClick={() => void runPresets()} disabled={busy}>
            {loading === "presets" ? <Spinner label="Đang chạy..." /> : "Chạy +7 / +14 / +28 ngày"}
          </button>
        </div>
        {presets && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Kịch bản</th>
                  <th>Ngày thu mới</th>
                  <th>Khuyến nghị khi chậm thu</th>
                  <th className="num">Số dư thấp nhất</th>
                  <th className="num">Số tuần âm</th>
                  <th className="num">Số dư tuần 26</th>
                  <th>Nguồn trả nợ</th>
                </tr>
              </thead>
              <tbody>
                {presets.results.map((r) => {
                  const weeks = r.stressed_analysis.forecast.weeks;
                  return (
                    <tr key={r.scenario.delay_days}>
                      <td>
                        <strong>Chậm {r.scenario.delay_days} ngày</strong>
                      </td>
                      <td>{fmtDate(r.scenario.revised_date)}</td>
                      <td>
                        <LabelBadge def={labelOf(DECISION, r.stressed_decision)} code={r.stressed_decision} />
                      </td>
                      <td className="num">
                        <Money value={r.stressed_analysis.forecast.lowest_balance_vnd} />
                        <div className="muted small">tuần {r.stressed_analysis.forecast.lowest_week}</div>
                      </td>
                      <td className="num">{weeks.filter((w) => w.balance_vnd < 0).length}</td>
                      <td className="num"><Money value={weeks[weeks.length - 1]?.balance_vnd} /></td>
                      <td>
                        <Verdict result={r} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {presets && new Set(presets.results.map((r) => r.stressed_analysis.forecast.funding_need_26w_vnd)).size === 1 && presets.results.length > 1 && (
          <p className="muted small">
            Nhu cầu vốn bằng nhau ở mọi mức chậm: đáy số dư đều ở tuần {presets.results[0].stressed_analysis.forecast.lowest_week},
            nên dời ngày thu thêm không làm đáy sâu hơn. Xem cột số tuần âm và số dư tuần 26 để phân biệt các kịch bản.
          </p>
        )}
        <p className="muted small">
          Danh sách chỉ gồm các khoản thu lớn nhất khớp được với dòng thu dự báo của tuần đó; hóa đơn có số còn phải thu
          lớn hơn dòng thu dự báo tuần tương ứng không mô phỏng được do giới hạn của dữ liệu.
        </p>
      </div>

      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}

      {result && (
        <div className="card card-primary">
          <div className="card-head">
            <div>
              <span className="eyebrow">Kịch bản đang xem</span>
              <h3>
                {result.scenario.invoice_id} chậm {result.scenario.delay_days} ngày
              </h3>
              <span className="muted small">
                {fmtDate(result.scenario.original_date)} → {fmtDate(result.scenario.revised_date)}
              </span>
            </div>
            <div className="stress-review-action"><Verdict result={result} />
              {canDraft && <button type="button" className="btn-secondary btn-sm" onClick={() => onReview(result)}>Chuyển duyệt kịch bản +{result.scenario.delay_days} ngày <ArrowRight size={15} /></button>}
            </div>
          </div>
          {comp && <div className="forecast-funding">
            <div><span>Nhu cầu cơ sở</span><strong><Money value={comp.baseline_funding_need_26w_vnd} precision={3} /></strong></div>
            <div><span>Nhu cầu khi chậm thu</span><strong><Money value={comp.stressed_funding_need_26w_vnd} precision={3} /></strong></div>
            <div><span>Chênh lệch</span><strong><Delta value={comp.funding_need_26w_delta_vnd} higherIsBetter={false} /></strong></div>
          </div>}
          {result.repayment_broken && Boolean(result.original_under_stress?.funding_gap_vnd) && (
            <p>Giữ khoản vay <strong><Money value={result.original_under_stress?.principal_vnd} precision={3} /></strong> sẽ còn thiếu <strong><Money value={result.original_under_stress?.funding_gap_vnd} precision={3} /></strong>.</p>
          )}
          {result.adjustments.find((item) => item.action === "dieu_chinh_phuong_an" || item.action === "doi_phuong_an") && (
            <p>Phương án tính lại đạt kiểm tra theo tuần. Cần xác minh lịch thu chi và hồ sơ trước khi tư vấn.</p>
          )}
          <RepaymentTable result={result} />
          {result.mapping_status === "horizon_exceeded" && (
            <Notice tone="warn" title="Khoản thu bị đẩy ra ngoài tuần 26">
              Kịch bản chưa xác minh được; hệ thống không giả định tiền về sau kỳ dự báo.
            </Notice>
          )}
          {result.risk_increased && <p className="text-danger small">Nhu cầu vốn hoặc rủi ro thanh khoản tăng.</p>}
          <div className="compare">
            <div>
              <span className="muted small">Khuyến nghị trước</span>
              <LabelBadge def={labelOf(DECISION, result.baseline_decision)} code={result.baseline_decision} />
            </div>
            <span className="arrow" aria-hidden="true">
              →
            </span>
            <div>
              <span className="muted small">Khuyến nghị sau</span>
              <LabelBadge def={labelOf(DECISION, result.stressed_decision)} code={result.stressed_decision} />
            </div>
          </div>

          {comp ? (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Chỉ tiêu (26 tuần)</th>
                    <th className="num">Trước stress</th>
                    <th className="num">Sau stress</th>
                    <th className="num">Chênh lệch</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Số dư thấp nhất</td>
                    <td className="num">
                      <Money value={comp.baseline_lowest_balance_vnd} />{" "}
                      <span className="muted small">(T{comp.baseline_lowest_week})</span>
                    </td>
                    <td className="num">
                      <Money value={comp.stressed_lowest_balance_vnd} />{" "}
                      <span className="muted small">(T{comp.stressed_lowest_week})</span>
                    </td>
                    <td className="num">
                      <Delta value={comp.lowest_balance_delta_vnd} higherIsBetter />
                    </td>
                  </tr>
                  <tr>
                    <td>Nhu cầu vốn 26 tuần</td>
                    <td className="num">
                      <Money value={comp.baseline_funding_need_26w_vnd} precision={3} />
                    </td>
                    <td className="num">
                      <Money value={comp.stressed_funding_need_26w_vnd} precision={3} />
                    </td>
                    <td className="num">
                      <Delta value={comp.funding_need_26w_delta_vnd} higherIsBetter={false} />
                    </td>
                  </tr>
                  <tr>
                    <td>Khoản thu được liệt kê trong dự báo</td>
                    <td className="num">
                      <Money value={comp.baseline_repayment_total_vnd} />
                    </td>
                    <td className="num">
                      <Money value={comp.stressed_repayment_total_vnd} />
                    </td>
                    <td className="num">
                      <Delta value={comp.repayment_total_delta_vnd} higherIsBetter />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          ) : (
            <p>
              Số dư thấp nhất: <Money value={result.scenario.base_lowest_balance_vnd} /> →{" "}
              <Money value={result.stressed_analysis.forecast.lowest_balance_vnd} />
            </p>
          )}

          {result.affected_repayment_sources.length > 0 && (
            <>
              <h4>Các khoản thu và thay đổi khi mô phỏng</h4>
              <ul className="item-list">
                {result.affected_repayment_sources.map((src) => (
                  <li key={`${src.record_id}-${src.impact}`}>
                    <LabelBadge def={labelOf(IMPACT, src.impact)} code={src.impact} />
                    <div>
                      <strong className="mono-text">{src.record_id}</strong>
                      <div className="muted small">{src.detail}</div>
                    </div>
                    <span className="item-amount">
                      <Money value={src.amount_vnd} />
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}

          {Boolean(result.retest_attempts?.length) && <>
            <h4>Kiểm tra lại các phương án sau stress-test</h4>
            <ul className="item-list">
              {result.retest_attempts?.map((attempt) => (
                <li key={attempt.product_id}>
                  <LabelBadge def={attempt.feasible
                    ? { label: "Đạt theo tuần", tone: "ok" }
                    : { label: "Chưa đạt", tone: "warn" }} />
                  <div>
                    <strong title={attempt.product_id}>
                      {result.stressed_analysis.ranked_options.find((item) => item.ma_san_pham === attempt.product_id)?.ten_san_pham ?? attempt.product_id}
                    </strong>
                    <div className="muted small">{attempt.reason}</div>
                    {attempt.repayment_source_ids.length > 0 && <div className="muted small">
                      Nguồn trả {attempt.repayment_source_ids.join(", ")}
                    </div>}
                  </div>
                  <Money value={attempt.amount_vnd} />
                </li>
              ))}
            </ul>
          </>}

          {result.adjustments.length > 0 && (
            <>
              <h4>Điều chỉnh khuyến nghị</h4>
              <ul className="item-list">
                {result.adjustments.map((a, i) => (
                  <li key={i}>
                    <LabelBadge def={labelOf(ADJUSTMENT, a.action)} code={a.action} />
                    <div>
                      {a.detail}
                      {a.suggested_product && <div className="muted small">Sản phẩm gợi ý: {a.suggested_product}</div>}
                    </div>
                    {a.suggested_amount_vnd !== null && (
                      <span className="item-amount">
                      <Money value={a.suggested_amount_vnd} precision={3} />
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}

          {result.non_credit_alternatives.length > 0 && (
            <>
              <h4>Ưu tiên giải pháp phi tín dụng (vay ít hơn hoặc không vay)</h4>
              <ul className="item-list">
                {result.non_credit_alternatives.map((lever) => (
                  <li key={lever.lever}>
                    <span className="badge info">{textOf(LEVER, lever.lever)}</span>
                    <div>
                      <strong>{lever.title}</strong>
                      <div className="muted small">{lever.description}</div>
                    </div>
                    <span className="item-amount">
                      <Money value={lever.potential_amount_vnd} />
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      {result?.comparison && <details className="details card">
        <summary>Xem cách tính chênh lệch nhu cầu vốn</summary>
        <p>Khoản thu {result.scenario.invoice_id} được chuyển từ {fmtDate(result.scenario.original_date)} sang {fmtDate(result.scenario.revised_date)}.</p>
        <p>Lấy nhu cầu vốn sau mô phỏng ({fmtVndFull(result.comparison.stressed_funding_need_26w_vnd)}) trừ nhu cầu vốn trước mô phỏng ({fmtVndFull(result.comparison.baseline_funding_need_26w_vnd)}). Chênh lệch {fmtVndFull(result.comparison.funding_need_26w_delta_vnd)}.</p>
        <p className="muted small">Nguồn · Khoản phải thu và dự báo dòng tiền theo tuần. Các biện pháp phi tín dụng đã chọn được áp dụng cho cả hai vế.</p>
      </details>}
      {baseline && consented && <div className="card forecast-chart-card">
        <div className="card-head"><h3>{result ? "Dòng tiền trước và sau mô phỏng" : "Dòng tiền cơ sở"}</h3></div>
        <CashflowChart baseline={baseline} simulated={result?.stressed_analysis.forecast} />
      </div>}

      {consented && <ScenarioComparison smeId={smeId} result={result} fundingPlan={fundingPlan} canDraft={canDraft} onReview={onSavedReview} />}
      {traces.length > 0 && (
        <details className="details card">
          <summary>Lịch sử điều phối AI gần đây ({traces.length}, đã che thông tin cá nhân)</summary>
          <div className="table-wrap">
            <table className="table compact">
              <thead>
                <tr>
                  <th>Mã</th>
                  <th>Câu hỏi</th>
                  <th>Hành động</th>
                  <th>Chế độ</th>
                  <th className="num">Thời gian</th>
                </tr>
              </thead>
              <tbody>
                {traces.map((t) => (
                  <tr key={t.trace_id}>
                    <td className="mono-text">{t.trace_id}</td>
                    <td>{t.question_masked}</td>
                    <td>
                      {textOf(CHAT_ACTION, t.action)}
                      {t.parsed_invoice_id && (
                        <div className="muted small">
                          {t.parsed_invoice_id}, +{t.parsed_delay_days} ngày
                        </div>
                      )}
                    </td>
                    <td>
                      {t.mode}/{t.status}
                    </td>
                    <td className="num">{t.latency_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}
