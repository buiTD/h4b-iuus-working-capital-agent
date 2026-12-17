import { FormEvent, useEffect, useState } from "react";
import {
  api,
  fmtDate,
  fmtVnd,
  fmtVndFull,
  Analysis,
  ChatResponse,
  ScenarioTrace,
  StressPresetResult,
  StressResult,
  SuggestedScenario,
} from "../api";
import { ADJUSTMENT, CHAT_ACTION, DECISION, IMPACT, labelOf, LEVER, textOf } from "../labels";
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
  if (result.repayment_broken) return <span className="badge danger lg">✕ Đứt nguồn trả nợ</span>;
  if (result.risk_increased) return <span className="badge warn lg">! Rủi ro tăng</span>;
  return <span className="badge ok lg">✓ Nguồn trả nợ an toàn</span>;
}

export default function StressTest({ smeId, consented, onGoConsent }: Props) {
  const [candidates, setCandidates] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<SuggestedScenario[]>([]);
  const [traces, setTraces] = useState<ScenarioTrace[]>([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [days, setDays] = useState(14);
  const [result, setResult] = useState<StressResult | null>(null);
  const [presets, setPresets] = useState<StressPresetResult | null>(null);
  const [question, setQuestion] = useState("");
  const [chatReply, setChatReply] = useState<ChatResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState<"" | "chat" | "manual" | "presets" | "candidates">("");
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
        setCandidates(suggestions.map((s) => s.invoice_id));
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
    setQuestion("");
    setChatReply(null);
    setError(null);
    setLoading("");
    if (consented) void refreshContext(smeId, ticket);
  }, [smeId, consented]);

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
      if (guard.isCurrent(ticket)) setResult(data);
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
      setResult(data.results[data.results.length - 1] ?? null);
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

  const ask = async (promptOverride?: string) => {
    const prompt = (promptOverride ?? question).trim();
    if (!prompt) return;
    if (promptOverride) setQuestion(promptOverride);
    const ticket = guard.next();
    setLoading("chat");
    setError(null);
    try {
      const reply = await api.chat(smeId, prompt);
      if (!guard.isCurrent(ticket)) return;
      setChatReply(reply);
      if (reply.stress_result) {
        setResult(reply.stress_result);
        setPresets(null);
      }
      try {
        const recent = await api.advisoryTraces(smeId, 8);
        if (guard.isCurrent(ticket)) setTraces(recent);
      } catch {
        // Keep chat result even if trace refresh fails.
      }
    } catch (e) {
      if (guard.isCurrent(ticket)) setError(e);
    } finally {
      if (guard.isCurrent(ticket)) setLoading("");
    }
  };

  const onAsk = (e: FormEvent) => {
    e.preventDefault();
    void ask();
  };

  const comp = result?.comparison ?? null;
  const fallback = chatReply?.manual_fallback ?? null;
  const mode = chatReply ? (chatReply.trace_mode ?? (chatReply.llm_used ? "llm" : "fallback")) : "";

  return (
    <section className="screen">
      <ScreenHeader
        step={5}
        title="Stress-test nguồn trả nợ"
        description="Giả định một khoản thu về chậm để xem khả năng trả nợ và khuyến nghị thay đổi thế nào."
      />

      <div className="card">
        <h3>Hỏi trợ lý AI</h3>
        {suggested.length > 0 && (
          <div className="chip-row" aria-label="Câu hỏi gợi ý">
            {suggested.map((item) => (
              <button
                key={`${item.invoice_id}-${item.delay_days}`}
                type="button"
                className="chip"
                disabled={busy}
                onClick={() => void ask(item.prompt)}
                title={item.prompt}
              >
                {item.label} · {fmtVnd(item.amount_vnd)}
              </button>
            ))}
          </div>
        )}
        <form className="ask-row" onSubmit={onAsk}>
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="VD: Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?"
            aria-label="Câu hỏi cho trợ lý AI"
          />
          <button type="submit" disabled={busy || !question.trim()}>
            {loading === "chat" ? <Spinner label="Đang trả lời..." /> : "Hỏi"}
          </button>
        </form>
        {chatReply && (
          <div className="reply-card">
            <div className="tag-row">
              <span className="badge info">{textOf(CHAT_ACTION, chatReply.action)}</span>
              <span className="badge neutral">{mode === "llm" ? "AI (LLM)" : "Luật dự phòng"}</span>
              {chatReply.trace_status && chatReply.trace_status !== "success" && (
                <span className="badge warn">{chatReply.trace_status}</span>
              )}
              {chatReply.timed_out && <span className="badge warn">AI quá thời gian</span>}
              {chatReply.trace_id && <span className="muted small">Mã truy vết {chatReply.trace_id}</span>}
            </div>
            <div className="reply">{chatReply.reply}</div>
            {fallback && (
              <Notice
                tone="warn"
                title="Có thể chạy thủ công"
                action={
                  fallback.suggested_invoice_id ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void runManual(fallback.suggested_invoice_id ?? "", fallback.suggested_delay_days ?? 14)
                      }
                    >
                      Chạy {fallback.suggested_invoice_id} chậm {fallback.suggested_delay_days} ngày
                    </button>
                  ) : undefined
                }
              >
                {fallback.reason}
              </Notice>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-head">
          <h3>Tự chọn kịch bản</h3>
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
              <select value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)}>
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
            <Verdict result={result} />
          </div>
          {result.mapping_status === "horizon_exceeded" && (
            <Notice tone="warn" title="Khoản thu bị đẩy ra ngoài tuần 26">
              Kịch bản chưa xác minh được; hệ thống không giả định tiền về sau kỳ dự báo.
            </Notice>
          )}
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
                      <Money value={comp.baseline_funding_need_26w_vnd} />
                    </td>
                    <td className="num">
                      <Money value={comp.stressed_funding_need_26w_vnd} />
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
