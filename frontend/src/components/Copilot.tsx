import { FormEvent, useState } from "react";
import { ArrowDownRight, ArrowUpRight, BookOpen, Send, ShieldCheck, Sparkles, X } from "lucide-react";
import { api, ChatResponse, StressResult } from "../api";
import { repaymentVerdict } from "../labels";
import { ErrorNotice, LabelBadge, Money, Notice, Spinner } from "./ui";

const PROMPTS = [
  "Nếu nguồn thu chính chậm 7 ngày thì sao?",
  "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?",
  "Nếu nguồn trả nợ chính về chậm 28 ngày thì sao?",
];

const TOOL_LABELS: Record<string, string> = {
  cashflow_analysis: "Đối chiếu dòng tiền cơ sở",
  diagnosis: "Chẩn đoán hồ sơ",
  stress_test: "Mô phỏng dòng tiền và kiểm tra nguồn trả",
  non_credit_simulation: "Mô phỏng phương án phi tín dụng",
};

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
  const [lastStress, setLastStress] = useState<StressResult | null>(null);
  const [priorStress, setPriorStress] = useState<StressResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const ask = async (value: string) => {
    const message = value.trim();
    if (busy || !message) return;
    const pendingInvoice = reply?.clarification?.invoice_id;
    const context = pendingInvoice
      ? { sme_id: smeId, invoice_id: pendingInvoice, delay_days: null }
      : lastStress && { sme_id: smeId, invoice_id: lastStress.scenario.invoice_id, delay_days: lastStress.scenario.delay_days };
    setInput("");
    setQuestion(message);
    setReply(null);
    setError(null);
    setBusy(true);
    try {
      const answer = await api.chat(smeId, message, context ?? undefined);
      const scenario = answer.stress_result;
      if (scenario) {
        setPriorStress(lastStress?.scenario.invoice_id === scenario.scenario.invoice_id
          && lastStress.scenario.delay_days !== scenario.scenario.delay_days ? lastStress : null);
        setLastStress(scenario);
      }
      setReply(answer);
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
  const clarification = reply?.clarification;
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
            {result ? <>
              <LabelBadge def={repaymentVerdict(result)} />
              <p>Kịch bản chậm {result.scenario.delay_days} ngày.
                {result.risk_increased && " Nhu cầu vốn hoặc rủi ro thanh khoản tăng."}
              </p>
            </> : <p className="copilot-reply-text">{reply.reply}</p>}
            {clarification && !clarification.invoice_id && clarification.candidate_invoice_ids.length > 0 &&
              <div className="copilot-result-actions" aria-label="Hóa đơn để mô phỏng">
                {clarification.candidate_invoice_ids.map((invoiceId) =>
                  <button type="button" className="btn-secondary btn-sm" key={invoiceId}
                    onClick={() => clarification.delay_days === null
                      ? setInput(`Hóa đơn ${invoiceId} chậm `)
                      : void ask(`Hóa đơn ${invoiceId} chậm ${clarification.delay_days} ngày`)}
                  >{invoiceId}</button>
                )}
              </div>}
            {comparison && <div className="copilot-deltas">
              <div><span>Nhu cầu trước</span><strong><Money value={comparison.baseline_funding_need_26w_vnd} precision={3} /></strong>
                <i aria-hidden="true" style={{ width: comparison.baseline_funding_need_26w_vnd / chartMax * 100 + "%" }} /></div>
              <div><span>Nhu cầu sau</span><strong><Money value={comparison.stressed_funding_need_26w_vnd} precision={3} /></strong>
                <i aria-hidden="true" style={{ width: comparison.stressed_funding_need_26w_vnd / chartMax * 100 + "%" }} /></div>
            </div>}
            {result && priorStress?.comparison && <p className="muted small">
              Kịch bản trước chậm {priorStress.scenario.delay_days} ngày cần{" "}
              <Money value={priorStress.comparison.stressed_funding_need_26w_vnd} precision={3} />.
            </p>}
            {result && <div className="copilot-result-actions">
              <span className="copilot-source"><BookOpen size={14} /> {result.scenario.invoice_id}</span>
              <button type="button" className="btn-secondary btn-sm" onClick={() => onStress(result)}>Xem chi tiết <ArrowDownRight size={14} /></button>
              <button type="button" className="btn-sm" onClick={() => onReview(result)}>Đưa vào RM Review</button>
            </div>}
            {result && <details className="details copilot-response-details"><summary>Diễn giải đầy đủ</summary><p className="copilot-reply-text">{reply.reply}</p></details>}
            {Boolean(reply.tool_runs?.length) && <details className="details copilot-response-details">
              <summary>Các bước đã chạy</summary>
              <ul className="bullet-list">{reply.tool_runs?.map((step) =>
                <li key={step}>{TOOL_LABELS[step] ?? step}</li>
              )}</ul>
            </details>}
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
