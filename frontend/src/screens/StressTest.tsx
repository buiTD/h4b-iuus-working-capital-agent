import { useEffect, useState } from "react";
import {
  api,
  fmtVnd,
  Analysis,
  ChatResponse,
  ScenarioTrace,
  StressPresetResult,
  StressResult,
  SuggestedScenario,
} from "../api";

export default function StressTest({ smeId }: { smeId: string }) {
  const [candidates, setCandidates] = useState<string[]>([]);
  const [suggested, setSuggested] = useState<SuggestedScenario[]>([]);
  const [traces, setTraces] = useState<ScenarioTrace[]>([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [days, setDays] = useState(14);
  const [result, setResult] = useState<StressResult | null>(null);
  const [presets, setPresets] = useState<StressPresetResult | null>(null);
  const [question, setQuestion] = useState("");
  const [chatReply, setChatReply] = useState<ChatResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const refreshContext = async (targetSme: string) => {
    try {
      const [suggestions, recentTraces] = await Promise.all([
        api.suggestedScenarios(targetSme),
        api.advisoryTraces(targetSme, 8),
      ]);
      setSuggested(suggestions);
      setTraces(recentTraces);
      if (suggestions.length > 0) {
        setCandidates(suggestions.map((s) => s.invoice_id));
        setInvoiceId(suggestions[0].invoice_id);
      }
    } catch {
      // Ignore silent auto-load errors (e.g. before RM grants consent in Screen 1).
    }
  };

  useEffect(() => {
    setCandidates([]);
    setSuggested([]);
    setTraces([]);
    setInvoiceId("");
    setDays(14);
    setResult(null);
    setQuestion("");
    setChatReply(null);
    setError("");
    void refreshContext(smeId);
  }, [smeId]);

  const loadCandidates = async () => {
    setError("");
    try {
      const analysis: Analysis = await api.analyze(smeId);
      const ids = analysis.stress_candidates.map((c) => c.record_id);
      setCandidates(ids);
      if (ids.length && !ids.includes(invoiceId)) setInvoiceId(ids[0]);
      await refreshContext(smeId);
    } catch (e) {
      setError(String(e));
    }
  };

  const runManual = async (targetInvoice = invoiceId, targetDays = days) => {
    if (!targetInvoice) return;
    setLoading(true);
    setError("");
    setPresets(null);
    try {
      setResult(await api.stressTest(smeId, targetInvoice, targetDays));
    } catch (e) {
      setError(String(e));
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  const runPresets = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.stressPresets(smeId, invoiceId || undefined);
      setPresets(data);
      setResult(data.results[data.results.length - 1] ?? null);
      if (data.invoice_id) setInvoiceId(data.invoice_id);
    } catch (e) {
      setError(String(e));
      setPresets(null);
    } finally {
      setLoading(false);
    }
  };

  const ask = async (promptOverride?: string) => {
    const prompt = (promptOverride ?? question).trim();
    if (!prompt) return;
    if (promptOverride) setQuestion(promptOverride);
    setLoading(true);
    setError("");
    try {
      const reply = await api.chat(smeId, prompt);
      setChatReply(reply);
      if (reply.stress_result) {
        setResult(reply.stress_result);
      }
      try {
        setTraces(await api.advisoryTraces(smeId, 8));
      } catch {
        // Keep chat result even if trace refresh fails.
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  const comp = result?.comparison ?? null;

  return (
    <section>
      <h2>Stress-Test Nguồn trả nợ</h2>
      <div className="card">
        <h3>Hỏi bằng ngôn ngữ tự nhiên (AI điều phối)</h3>
        {suggested.length > 0 && (
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "10px" }}>
            {suggested.map((item) => (
              <button
                key={`${item.invoice_id}-${item.delay_days}`}
                type="button"
                disabled={loading}
                onClick={() => void ask(item.prompt)}
              >
                {item.label} ({fmtVnd(item.amount_vnd)})
              </button>
            ))}
          </div>
        )}
        <div className="chat-row">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="VD: Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?"
          />
          <button onClick={() => void ask()} disabled={loading}>
            Hỏi
          </button>
        </div>
        {chatReply && (
          <>
            <p style={{ marginTop: "8px", fontSize: "0.9em" }}>
              <strong>Hành động:</strong> {chatReply.action} ·{" "}
              <strong>Chế độ:</strong> {chatReply.trace_mode ?? (chatReply.llm_used ? "llm" : "fallback")}{" "}
              · <strong>Trạng thái:</strong> {chatReply.trace_status ?? "success"}
              {chatReply.trace_id ? ` · Trace ${chatReply.trace_id}` : ""}
            </p>
            <pre className="reply">{chatReply.reply}</pre>
            {chatReply.manual_fallback && (
              <div style={{ marginTop: "8px", padding: "8px", border: "1px solid #d97706" }}>
                <p>
                  <strong>Phương án thao tác tay:</strong> {chatReply.manual_fallback.reason}
                </p>
                {chatReply.manual_fallback.suggested_invoice_id && (
                  <button
                    type="button"
                    disabled={loading}
                    onClick={() =>
                      void runManual(
                        chatReply.manual_fallback?.suggested_invoice_id ?? "",
                        chatReply.manual_fallback?.suggested_delay_days ?? 14,
                      )
                    }
                  >
                    Chạy thủ công ({chatReply.manual_fallback.suggested_invoice_id} chậm{" "}
                    {chatReply.manual_fallback.suggested_delay_days} ngày)
                  </button>
                )}
              </div>
            )}
          </>
        )}
      </div>

      <div className="card">
        <h3>Chọn thủ công (fallback khi AI timeout hoặc cần tinh chỉnh)</h3>
        <button onClick={() => void loadCandidates()}>Tải danh sách hóa đơn có thể stress-test</button>
        {candidates.length > 0 && (
          <div className="chat-row" style={{ marginTop: "8px" }}>
            <select value={invoiceId} onChange={(e) => setInvoiceId(e.target.value)}>
              {candidates.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
            <label>
              Chậm {days} ngày
              <input
                type="range"
                min={1}
                max={28}
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              />
            </label>
            <button onClick={() => void runManual()} disabled={loading}>
              Chạy stress-test
            </button>
          </div>
        )}
        <div style={{ marginTop: "8px" }}>
          <button type="button" onClick={() => void runPresets()} disabled={loading}>
            Chạy 3 preset mặc định (+7 / +14 / +28 ngày)
          </button>
        </div>
        {presets && (
          <table style={{ marginTop: "8px" }}>
            <thead>
              <tr>
                <th>Preset</th>
                <th>Quyết định sau stress</th>
                <th>Đáy số dư</th>
                <th>Đứt nguồn trả nợ</th>
              </tr>
            </thead>
            <tbody>
              {presets.results.map((r) => (
                <tr key={r.scenario.delay_days}>
                  <td>+{r.scenario.delay_days} ngày</td>
                  <td>{r.stressed_decision}</td>
                  <td>{fmtVnd(r.stressed_analysis.forecast.lowest_balance_vnd)}</td>
                  <td>{r.repayment_broken ? "Có" : r.risk_increased ? "Rủi ro tăng" : "Không"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {error && <p className="error">{error}</p>}

      {result && (
        <div className="card">
          <h3>
            Kết quả: {result.scenario.invoice_id} chậm {result.scenario.delay_days} ngày (
            {result.scenario.original_date} → {result.scenario.revised_date})
          </h3>
          {result.mapping_status === "horizon_exceeded" && (
            <p className="error">
              Khoản thu sau dịch chuyển vượt quá tuần 26 — kịch bản ở trạng thái chưa xác minh
              (unverified), không giả định tiền xuất hiện sau kỳ dự báo.
            </p>
          )}
          <p>
            Đáy số dư trước: {fmtVnd(result.scenario.base_lowest_balance_vnd)} — Sau:{" "}
            {fmtVnd(result.stressed_analysis.forecast.lowest_balance_vnd)} —{" "}
            {result.repayment_broken ? (
              <span className="badge danger">ĐỨT nguồn trả nợ</span>
            ) : result.risk_increased ? (
              <span className="badge danger">Rủi ro tăng</span>
            ) : (
              <span className="badge ok">Nguồn trả nợ an toàn</span>
            )}
          </p>

          {comp && (
            <>
              <h4>So sánh Trước / Sau (26 tuần)</h4>
              <table>
                <thead>
                  <tr>
                    <th>Chỉ tiêu</th>
                    <th>Trước stress</th>
                    <th>Sau stress</th>
                    <th>Chênh lệch</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Đáy số dư</td>
                    <td>
                      {fmtVnd(comp.baseline_lowest_balance_vnd)} (tuần {comp.baseline_lowest_week})
                    </td>
                    <td>
                      {fmtVnd(comp.stressed_lowest_balance_vnd)} (tuần {comp.stressed_lowest_week})
                    </td>
                    <td>{fmtVnd(comp.lowest_balance_delta_vnd)}</td>
                  </tr>
                  <tr>
                    <td>Nhu cầu vốn 26 tuần</td>
                    <td>{fmtVnd(comp.baseline_funding_need_26w_vnd)}</td>
                    <td>{fmtVnd(comp.stressed_funding_need_26w_vnd)}</td>
                    <td>{fmtVnd(comp.funding_need_26w_delta_vnd)}</td>
                  </tr>
                  <tr>
                    <td>Tổng nguồn trả nợ</td>
                    <td>{fmtVnd(comp.baseline_repayment_total_vnd)}</td>
                    <td>{fmtVnd(comp.stressed_repayment_total_vnd)}</td>
                    <td>{fmtVnd(comp.repayment_total_delta_vnd)}</td>
                  </tr>
                </tbody>
              </table>
            </>
          )}

          {result.affected_repayment_sources.length > 0 && (
            <>
              <h4>Nguồn trả nợ bị ảnh hưởng</h4>
              <ul className="mono-list">
                {result.affected_repayment_sources.map((src) => (
                  <li key={`${src.record_id}-${src.impact}`}>
                    <strong>
                      [{src.impact}] {src.record_id}
                    </strong>{" "}
                    ({fmtVnd(src.amount_vnd)}): {src.detail}
                  </li>
                ))}
              </ul>
            </>
          )}

          <h4>Đề xuất điều chỉnh khuyến nghị</h4>
          <ul className="mono-list">
            {result.adjustments.map((a, i) => (
              <li key={i}>
                <strong>[{a.action}]</strong> {a.detail}
              </li>
            ))}
          </ul>

          {result.non_credit_alternatives.length > 0 && (
            <>
              <h4>Phương án phi tín dụng ưu tiên (Vay ít hơn / Không vay)</h4>
              <ul className="mono-list">
                {result.non_credit_alternatives.map((lever) => (
                  <li key={lever.lever}>
                    <strong>[{lever.lever}]</strong> {lever.title} (
                    {fmtVnd(lever.potential_amount_vnd)}): {lever.description}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      {traces.length > 0 && (
        <div className="card">
          <h3>Dấu vết điều phối AI gần đây (đã che PII)</h3>
          <ul className="mono-list">
            {traces.map((t) => (
              <li key={t.trace_id}>
                <strong>{t.trace_id}</strong> [{t.mode}/{t.status}] action={t.action}{" "}
                {t.parsed_invoice_id ? `(${t.parsed_invoice_id}, +${t.parsed_delay_days}d) ` : ""}
                {t.latency_ms}ms — "{t.question_masked}"
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
