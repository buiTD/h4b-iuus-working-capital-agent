import { useEffect, useState } from "react";
import { ArrowRight } from "lucide-react";
import CashflowChart from "../components/CashflowChart";
import {
  api,
  fmtDate,
  fmtVnd,
  fmtVndFull,
  Analysis,
  CashflowForecast,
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
  consented: boolean;
  onGoConsent: () => void;
  copilotResult: StressResult | null;
  manualDraft: { invoiceId: string | null; days: number } | null;
  onReview: (result: StressResult) => void;
  onComplete: () => void;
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

export default function StressTest({ smeId, consented, onGoConsent, copilotResult, manualDraft, onReview, onComplete }: Props) {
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
      const [suggestions, recentTraces] = await Promise.all([
        api.suggestedScenarios(targetSme),
        api.advisoryTraces(targetSme, 8),
      ]);
      if (!guard.isCurrent(ticket)) return;
      setSuggested(suggestions);
      setTraces(recentTraces);
      if (suggestions.length > 0) {
        setCandidates((current) => Array.from(new Set([...current, ...suggestions.map((s) => s.invoice_id)])));
        setInvoiceId((current) => current || suggestions[0].invoice_id);
      }
    } catch {
      // Silent auto-load: errors surface when the RM runs an action explicitly.
    }
  };

  useEffect(() => {
    const ticket = guard.next();
    setCandidates([]);
    setSuggested([]);
    setTraces([]);
    setInvoiceId("");
    setDays(14);
    setResult(null);
    setPresets(null);
    setError(null);
    setLoading("");
    if (consented) void refreshContext(smeId, ticket);
    return () => guard.cancel();
  }, [smeId, consented]);

  useEffect(() => {
    if (!consented) return;
    let active = true;
    void api.forecast(smeId).then((value) => {
      if (active) setBaseline(value);
    }).catch(() => {
      if (active) setBaseline(null);
    });
    return () => { active = false; };
  }, [smeId, consented]);

  useEffect(() => {
    if (!copilotResult) return;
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
      const analysis: Analysis = await api.analyze(smeId);
      if (!guard.isCurrent(ticket)) return;
      const ids = analysis.stress_candidates.map((c) => c.record_id);
      setCandidates(ids);
      if (ids.length && !ids.includes(invoiceId)) setInvoiceId(ids[0]);
      await refreshContext(smeId, ticket);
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
      const data = await api.stressTest(smeId, targetInvoice, targetDays);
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
      const data = await api.stressPresets(smeId, invoiceId || undefined);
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
      />

      <div className="card">
        <div className="card-head">
          <h3>Kịch bản nguồn thu</h3>
          <button type="button" className="btn-secondary btn-sm" onClick={() => void loadCandidates()} disabled={busy}>
            {loading === "candidates" ? <Spinner label="Đang tải..." /> : "Tải danh sách khoản thu"}
          </button>
        </div>
        {candidates.length === 0 ? (
          <p className="muted">Nhấn “Tải danh sách khoản thu” để chọn hóa đơn cần stress-test.</p>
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
                  <th>Khuyến nghị sau stress</th>
                  <th className="num">Số dư thấp nhất</th>
                  <th>Nguồn trả nợ</th>
                </tr>
              </thead>
              <tbody>
                {presets.results.map((r) => (
                  <tr key={r.scenario.delay_days}>
                    <td>
                      <strong>Chậm {r.scenario.delay_days} ngày</strong>
                    </td>
                    <td>
                      <LabelBadge def={labelOf(DECISION, r.stressed_decision)} code={r.stressed_decision} />
                    </td>
                    <td className="num">
                      <Money value={r.stressed_analysis.forecast.lowest_balance_vnd} />
                    </td>
                    <td>
                      <Verdict result={r} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}

      {baseline && <div className="card forecast-chart-card">
        <div className="card-head"><h3>{result ? "Dòng tiền trước và sau mô phỏng" : "Dòng tiền cơ sở"}</h3></div>
        <CashflowChart baseline={baseline} simulated={result?.stressed_analysis.forecast} />
      </div>}

      {result && (
        <div className="card card-primary">
          <div className="card-head">
            <div>
              <span className="eyebrow">Kết quả stress-test</span>
              <h3>
                {result.scenario.invoice_id} chậm {result.scenario.delay_days} ngày
              </h3>
              <span className="muted small">
                {fmtDate(result.scenario.original_date)} → {fmtDate(result.scenario.revised_date)}
              </span>
            </div>
            <div className="stress-review-action"><Verdict result={result} />
              <button type="button" className="btn-secondary btn-sm" onClick={() => onReview(result)}>Đưa vào RM Review <ArrowRight size={15} /></button>
            </div>
          </div>
          {comp && <div className="forecast-funding">
            <div><span>Nhu cầu cơ sở</span><strong><Money value={comp.baseline_funding_need_26w_vnd} precision={3} /></strong></div>
            <div><span>Nhu cầu khi chậm thu</span><strong><Money value={comp.stressed_funding_need_26w_vnd} precision={3} /></strong></div>
            <div><span>Chênh lệch</span><strong><Delta value={comp.funding_need_26w_delta_vnd} higherIsBetter={false} /></strong></div>
          </div>}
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
                    <td>Tổng nguồn trả nợ</td>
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
              <h4>Nguồn trả nợ bị ảnh hưởng</h4>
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
                    <strong>{attempt.product_id}</strong>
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
                        <Money value={a.suggested_amount_vnd} />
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
