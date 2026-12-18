import { FormEvent, useState } from "react";
import { ArrowDownRight, ArrowUpRight, BookOpen, Send, ShieldCheck, Sparkles, X } from "lucide-react";
import { api, ChatResponse, StressResult } from "../api";
import { ErrorNotice, Money, Notice, Spinner } from "./ui";

const PROMPTS = [
  "Nếu nguồn thu chính chậm 7 ngày thì sao?",
  "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?",
  "Nếu nguồn trả nợ chính về chậm 28 ngày thì sao?",
];

interface Props {
  smeId: string;
  onClose: () => void;
  onStress: (result: StressResult) => void;
  onManual: (draft: { invoiceId: string | null; days: number }) => void;
  onReview: (result: StressResult) => void;
}

export default function Copilot({ smeId, onClose, onStress, onManual, onReview }: Props) {
  const [input, setInput] = useState("");
  const [question, setQuestion] = useState("");
  const [reply, setReply] = useState<ChatResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const ask = async (value: string) => {
    const message = value.trim();
    if (busy || !message) return;
    setInput("");
    setQuestion(message);
    setReply(null);
    setError(null);
    setBusy(true);
    try {
      setReply(await api.chat(smeId, message));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void ask(input);
  };

  const result = reply?.stress_result;
  const fallback = reply?.manual_fallback;
  const comparison = result?.comparison;
  const chartMax = Math.max(1, comparison?.baseline_funding_need_26w_vnd ?? 0, comparison?.stressed_funding_need_26w_vnd ?? 0);

  return (
    <aside className="copilot-panel" aria-label="Trợ lý Stress-test">
      <div className="copilot-heading">
        <span className="copilot-symbol"><Sparkles size={20} /></span>
        <div><h2>Trợ lý Stress-test</h2><span>Hồ sơ {smeId}</span></div>
        <button type="button" className="icon-button btn-secondary" aria-label="Đóng trợ lý" onClick={onClose}><X size={17} /></button>
      </div>
      <div className="copilot-scroll">
        <div className="copilot-intro">
          <h3>Thử kịch bản khoản thu về chậm</h3>
          <p>Nhập mã hóa đơn và số ngày chậm để engine tính lại dòng tiền và nguồn trả nợ.</p>
        </div>
        <div className="copilot-prompts">
          <h3>Câu hỏi gợi ý</h3>
          {PROMPTS.map((text) => <button type="button" className="copilot-prompt" key={text}
            disabled={busy} onClick={() => void ask(text)}>
            <span>{text}</span><ArrowUpRight size={15} />
          </button>)}
        </div>
        <div className="copilot-conversation" aria-live="polite">
          {question && <p className="copilot-question">{question}</p>}
          {busy && <div className="copilot-answer"><Spinner label="Đang xử lý yêu cầu…" /></div>}
          {error !== null && <ErrorNotice error={error} />}
          {reply && <div className="copilot-answer">
            <div className="copilot-response-label"><Sparkles size={15} /> {reply.llm_used ? "Phản hồi AI" : "Phản hồi từ engine"}</div>
            {result ? <p>
              {result.mapping_status === "horizon_exceeded" ? "Khoản thu nằm ngoài kỳ dự báo." : result.repayment_broken
                ? "Nguồn trả nợ bị gián đoạn." : result.risk_increased ? "Nhu cầu vốn hoặc rủi ro tăng." : "Engine chưa ghi nhận rủi ro tăng."}
              {" "}Kịch bản chậm {result.scenario.delay_days} ngày.
            </p> : <p className="copilot-reply-text">{reply.reply}</p>}
            {comparison && <div className="copilot-deltas">
              <div><span>Nhu cầu trước</span><strong><Money value={comparison.baseline_funding_need_26w_vnd} precision={3} /></strong>
                <i aria-hidden="true" style={{ width: comparison.baseline_funding_need_26w_vnd / chartMax * 100 + "%" }} /></div>
              <div><span>Nhu cầu sau</span><strong><Money value={comparison.stressed_funding_need_26w_vnd} precision={3} /></strong>
                <i aria-hidden="true" style={{ width: comparison.stressed_funding_need_26w_vnd / chartMax * 100 + "%" }} /></div>
            </div>}
            {result && <div className="copilot-result-actions">
              <span className="copilot-source"><BookOpen size={14} /> {result.scenario.invoice_id}</span>
              <button type="button" className="btn-secondary btn-sm" onClick={() => onStress(result)}>Xem chi tiết <ArrowDownRight size={14} /></button>
              <button type="button" className="btn-sm" onClick={() => onReview(result)}>Đưa vào RM Review</button>
            </div>}
            {result && <details className="details copilot-response-details"><summary>Diễn giải đầy đủ</summary><p className="copilot-reply-text">{reply.reply}</p></details>}
            {fallback && <Notice tone="warn" title="Có thể chọn thủ công" action={
              <button type="button" className="btn-secondary btn-sm" onClick={() => onManual({ invoiceId: fallback.suggested_invoice_id, days: fallback.suggested_delay_days })}>Mở stress-test</button>
            }>{fallback.reason}</Notice>}
          </div>}
        </div>
      </div>
      <form className="copilot-composer" onSubmit={submit}>
        <textarea rows={2} aria-label="Câu hỏi cho AI Copilot" placeholder="Nhập câu hỏi về hồ sơ…" maxLength={1000}
          value={input} disabled={busy} onChange={(event) => setInput(event.target.value)} />
        <div><span><ShieldCheck size={13} /> RM xác minh trước khi tư vấn</span>
          <button type="submit" aria-label="Gửi câu hỏi" className="icon-button" disabled={busy || !input.trim()}><Send size={17} /></button>
        </div>
      </form>
    </aside>
  );
}
