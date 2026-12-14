import { useState } from "react";
import { api, fmtVnd, Analysis, StressResult, ChatResponse } from "../api";

export default function StressTest({ smeId }: { smeId: string }) {
  const [candidates, setCandidates] = useState<string[]>([]);
  const [invoiceId, setInvoiceId] = useState("");
  const [days, setDays] = useState(14);
  const [result, setResult] = useState<StressResult | null>(null);
  const [question, setQuestion] = useState("");
  const [chatReply, setChatReply] = useState<ChatResponse | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const loadCandidates = async () => {
    setError("");
    try {
      const analysis: Analysis = await api.analyze(smeId);
      const ids = analysis.stress_candidates.map((c) => c.record_id);
      setCandidates(ids);
      if (ids.length && !ids.includes(invoiceId)) setInvoiceId(ids[0]);
    } catch (e) {
      setError(String(e));
    }
  };

  const run = async () => {
    if (!invoiceId) return;
    setLoading(true);
    setError("");
    try {
      setResult(await api.stressTest(smeId, invoiceId, days));
    } catch (e) {
      setError(String(e));
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  const ask = async () => {
    if (!question.trim()) return;
    setLoading(true);
    setError("");
    try {
      const reply = await api.chat(smeId, question);
      setChatReply(reply);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <h2>Stress-Test Nguồn trả nợ</h2>
      <div className="card">
        <h3>Hỏi bằng ngôn ngữ tự nhiên (AI điều phối)</h3>
        <div className="chat-row">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="VD: Nếu hóa đơn HD-0042 về chậm 14 ngày thì sao?"
          />
          <button onClick={ask} disabled={loading}>
            Hỏi
          </button>
        </div>
        {chatReply && (
          <pre className="reply">
            [{chatReply.action} — {chatReply.llm_used ? "LLM" : "fallback"}]{"\n"}
            {chatReply.reply}
          </pre>
        )}
      </div>
      <div className="card">
        <h3>Chọn thủ công (fallback khi LLM lỗi)</h3>
        <button onClick={loadCandidates}>Tải danh sách hóa đơn có thể stress-test</button>
        {candidates.length > 0 && (
          <div className="chat-row">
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
            <button onClick={run} disabled={loading}>
              Chạy stress-test
            </button>
          </div>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {result && (
        <div className="card">
          <h3>
            Kết quả: {result.scenario.invoice_id} chậm {result.scenario.delay_days} ngày (
            {result.scenario.original_date} → {result.scenario.revised_date})
          </h3>
          <p>
            Đáy số dư trước: {fmtVnd(result.scenario.base_lowest_balance_vnd)} — Sau:{" "}
            {fmtVnd(result.stressed_analysis.forecast.lowest_balance_vnd)} —{" "}
            {result.repayment_broken ? (
              <span className="badge danger">ĐỨT nguồn trả nợ</span>
            ) : (
              <span className="badge ok">Nguồn trả nợ an toàn</span>
            )}
          </p>
          <ul className="mono-list">
            {result.adjustments.map((a, i) => (
              <li key={i}>
                <strong>[{a.action}]</strong> {a.detail}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
