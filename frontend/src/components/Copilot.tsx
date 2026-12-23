import { FormEvent, useEffect, useRef, useState } from "react";
import { ArrowDownRight, ArrowUpRight, BookOpen, Send, ShieldCheck, Sparkles, X } from "lucide-react";
import { api, ChatResponse, fmtDate, NonCreditPlan, StressResult } from "../api";
import { repaymentVerdict } from "../labels";
import { ErrorNotice, LabelBadge, Money, Notice, Spinner } from "./ui";

const PROMPTS = [
  "Nếu nguồn thu chính chậm 7 ngày thì sao?",
  "Nếu nguồn thu lớn nhất về chậm 14 ngày thì sao?",
  "Nếu nguồn trả nợ chính về chậm 28 ngày thì sao?",
];

const TOOL_LABELS: Record<string, string> = {
  cashflow_analysis: "Đối chiếu dòng tiền của phương án đang xem",
  diagnosis: "Chẩn đoán hồ sơ",
  stress_test: "Mô phỏng dòng tiền và kiểm tra nguồn trả",
  non_credit_simulation: "Mô phỏng phương án phi tín dụng",
  policy_lookup: "Đối chiếu quy tắc nghiệp vụ",
  classify_request: "Xác định yêu cầu của RM",
};

const FALLBACK_LABELS = {
  not_configured: "Trợ lý AI chưa được bật trong môi trường này.",
  timeout: "Mô hình AI phản hồi quá thời gian chờ.",
  provider_error: "Kết nối với mô hình AI bị gián đoạn.",
  invalid_output: "Phản hồi của mô hình AI không đạt kiểm tra dữ liệu.",
  scenario_mismatch: "Cách AI hiểu câu hỏi chưa khớp với hóa đơn hoặc số ngày bạn yêu cầu.",
};

interface Props {
  smeId: string;
  fundingPlan: NonCreditPlan | null;
  onClose: () => void;
  onStress: (result: StressResult) => void;
  onManual: (draft: { invoiceId: string | null; days: number }) => void;
  viewedScenario: StressResult | null;
}

interface Turn {
  id: number;
  question: string;
  reply: ChatResponse | null;
  error: unknown;
  priorStress: StressResult | null;
}

export default function Copilot({ smeId, fundingPlan, onClose, onStress, onManual, viewedScenario }: Props) {
  const [input, setInput] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [lastStress, setLastStress] = useState<StressResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [llmConfigured, setLlmConfigured] = useState<boolean | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const nextId = useRef(1);
  const lastReply = [...turns].reverse().find((turn) => turn.reply)?.reply ?? null;

  useEffect(() => {
    let current = true;
    void api.advisoryStatus().then((status) => {
      if (current) setLlmConfigured(status.llm_configured);
    }).catch(() => {});
    return () => { current = false; };
  }, []);

  useEffect(() => {
    const box = scrollRef.current;
    const latest = box?.querySelector(".copilot-turn:last-child");
    if (!box || !latest) return;
    const top = box.scrollTop + latest.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
    box.scrollTo({ top, behavior: "instant" });
  }, [turns]);

  const ask = async (value: string) => {
    const message = value.trim();
    if (busy || !message) return;
    const pendingInvoice = lastReply?.clarification?.invoice_id;
    const previous = lastStress ?? viewedScenario;
    const context = pendingInvoice
      ? { sme_id: smeId, invoice_id: pendingInvoice, delay_days: null }
      : previous && { sme_id: smeId, invoice_id: previous.scenario.invoice_id, delay_days: previous.scenario.delay_days };
    const id = nextId.current++;
    setInput("");
    setTurns((current) => [...current, { id, question: message, reply: null, error: null, priorStress: null }]);
    setBusy(true);
    try {
      const answer = await api.chat(smeId, message, context ?? undefined, fundingPlan);
      const scenario = answer.stress_result;
      let prior: StressResult | null = null;
      if (scenario) {
        prior = previous?.scenario.invoice_id === scenario.scenario.invoice_id
          && previous.scenario.delay_days !== scenario.scenario.delay_days ? previous : null;
        setLastStress(scenario);
      }
      setTurns((current) => current.map((turn) => turn.id === id ? { ...turn, reply: answer, priorStress: prior } : turn));
    } catch (err) {
      setTurns((current) => current.map((turn) => turn.id === id ? { ...turn, error: err } : turn));
    } finally {
      setBusy(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void ask(input);
  };

  return (
    <aside className="copilot-panel" aria-label="Trợ lý Stress-test">
      <div className="copilot-heading">
        <span className="copilot-symbol"><Sparkles size={20} /></span>
        <div><h2>Trợ lý Stress-test</h2><span>Hồ sơ {smeId}</span></div>
        {turns.length > 0 && <button type="button" className="btn-secondary btn-sm" disabled={busy}
          onClick={() => { setTurns([]); setLastStress(null); }}>Cuộc trò chuyện mới</button>}
        <button type="button" className="icon-button btn-secondary" aria-label="Đóng trợ lý" onClick={onClose}><X size={17} /></button>
      </div>
      <div className="copilot-scroll" ref={scrollRef}>
        <div className="copilot-intro">
          <h3>Hỏi đáp về hồ sơ và kịch bản thu chậm</h3>
          <p>Bạn có thể thử một khoản thu về chậm, hỏi vì sao doanh nghiệp cần vốn hoặc tìm cách giảm nhu cầu vay.</p>
          {llmConfigured !== null && <p className="muted small" data-testid="copilot-mode">{llmConfigured
            ? "AI (LLM) đọc câu hỏi · engine tính số liệu"
            : "Chưa cấu hình LLM trên máy chủ: trợ lý đọc câu hỏi theo quy tắc"}</p>}
        </div>
        {turns.length === 0 && <div className="copilot-prompts">
          <h3>Câu hỏi gợi ý</h3>
          {PROMPTS.map((text) => <button type="button" className="copilot-prompt" key={text}
            disabled={busy} onClick={() => void ask(text)}>
            <span>{text}</span><ArrowUpRight size={15} />
          </button>)}
        </div>}
        <div className="copilot-conversation" aria-live="polite">
          {turns.map((turn) => <div key={turn.id} className="copilot-turn" data-testid="copilot-turn">
            <p className="copilot-question">{turn.question}</p>
            {turn.reply === null && turn.error === null && <div className="copilot-answer"><Spinner label="Đang xử lý yêu cầu…" /></div>}
            {turn.error !== null && <ErrorNotice error={turn.error} />}
            {turn.reply && <Answer reply={turn.reply} priorStress={turn.priorStress} viewedScenario={viewedScenario}
              busy={busy} onAsk={(text) => void ask(text)} onDraft={setInput} onStress={onStress} onManual={onManual} />}
          </div>)}
        </div>
        {turns.length > 0 && <div className="copilot-followups">
          {PROMPTS.slice(1, 3).map((text) => <button type="button" className="btn-secondary btn-sm" key={text}
            disabled={busy} onClick={() => void ask(text)}>{text}</button>)}
        </div>}
      </div>
      <form className="copilot-composer" onSubmit={submit}>
        <textarea rows={2} aria-label="Câu hỏi cho trợ lý" placeholder="Nhập câu hỏi về hồ sơ… (Enter để gửi, Shift+Enter xuống dòng)" maxLength={1000}
          value={input} disabled={busy} onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void ask(input);
            }
          }} />
        <div><span><ShieldCheck size={13} /> RM xác minh trước khi tư vấn</span>
          <button type="submit" aria-label="Gửi câu hỏi" className="icon-button" disabled={busy || !input.trim()}><Send size={17} /></button>
        </div>
      </form>
    </aside>
  );
}

function Answer({ reply, priorStress, viewedScenario, busy, onAsk, onDraft, onStress, onManual }: {
  reply: ChatResponse;
  priorStress: StressResult | null;
  viewedScenario: StressResult | null;
  busy: boolean;
  onAsk: (text: string) => void;
  onDraft: (text: string) => void;
  onStress: (result: StressResult) => void;
  onManual: (draft: { invoiceId: string | null; days: number }) => void;
}) {
  const result = reply.stress_result;
  const fallback = reply.manual_fallback;
  const fallbackReason = reply.fallback_reason;
  const clarification = reply.clarification;
  const comparison = result?.comparison;
  const [lead, ...details] = reply.reply.split(/\n\n+/);
  const applied = Boolean(result && viewedScenario?.scenario.invoice_id === result.scenario.invoice_id
    && viewedScenario.scenario.delay_days === result.scenario.delay_days);
  const chartMax = Math.max(1, comparison?.baseline_funding_need_26w_vnd ?? 0, comparison?.stressed_funding_need_26w_vnd ?? 0);

  return <div className="copilot-answer" data-testid="copilot-answer">
    <div className="copilot-response-label"><Sparkles size={15} /> {reply.llm_used
      ? "AI đọc câu hỏi · hệ thống tính số liệu"
      : clarification && !fallbackReason ? "Cần xác nhận kịch bản" : "Phân tích theo quy tắc"}</div>
    {fallbackReason && <Notice tone={fallbackReason === "not_configured" ? "info" : "warn"}
      title={fallbackReason === "not_configured" ? "Đang dùng quy tắc chuẩn" : "Đã chuyển sang quy tắc chuẩn"}
      action={fallback && <button type="button" className="btn-secondary btn-sm"
        onClick={() => onManual({ invoiceId: fallback.suggested_invoice_id, days: fallback.suggested_delay_days })}
      >Mở mô phỏng thủ công</button>}>
      {((fallbackReason === "timeout" || fallbackReason === "provider_error") && fallback?.reason)
        || FALLBACK_LABELS[fallbackReason]}
      {" "}{clarification ? "Bạn cần xác nhận kịch bản trước khi chạy mô phỏng." : "Hệ thống dùng quy tắc đã kiểm tra và bộ tính dòng tiền để xử lý lượt này."}
    </Notice>}
    {result ? <>
      <LabelBadge def={repaymentVerdict(result)} />
      <p className="copilot-reply-text">{lead}</p>
    </> : <p className="copilot-reply-text">{reply.reply}</p>}
    {clarification && !clarification.invoice_id && clarification.candidate_invoice_ids.length > 0 &&
      <div className="copilot-result-actions" aria-label="Hóa đơn để mô phỏng">
        {clarification.candidate_invoice_ids.map((invoiceId) => {
          const invoice = clarification.invoice_choices?.find((item) => item.invoice_id === invoiceId);
          return <button type="button" className="btn-secondary btn-sm" key={invoiceId} disabled={busy}
            onClick={() => clarification.delay_days === null
              ? onDraft(`Hóa đơn ${invoiceId} chậm `)
              : onAsk(`Hóa đơn ${invoiceId} chậm ${clarification.delay_days} ngày`)}
          ><span>{invoiceId}{invoice && <> · <Money value={invoice.amount_vnd} /> · {fmtDate(invoice.expected_date)}</>}</span></button>;
        })}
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
      {applied ? <span className="muted small">Đang xem kịch bản +{result.scenario.delay_days} ngày</span>
        : <button type="button" className="btn-sm" onClick={() => onStress(result)}>
          Áp dụng kịch bản +{result.scenario.delay_days} ngày <ArrowDownRight size={14} />
        </button>}
    </div>}
    {result && details.length > 0 && <details className="details copilot-response-details">
      <summary>Chi tiết kịch bản</summary><p className="copilot-reply-text">{details.join("\n\n")}</p>
    </details>}
    {Boolean(reply.references?.length) && <details className="details copilot-response-details" open={!result}>
      <summary>Quy tắc tham chiếu</summary>
      <ul className="bullet-list">{reply.references?.map((reference) =>
        <li key={reference.id}>
          <strong>{reference.title}</strong>
          <p>{reference.excerpt}</p>
          <small className="muted">{reference.source}</small>
        </li>
      )}</ul>
    </details>}
    {Boolean(reply.tool_runs?.length) && <details className="details copilot-response-details">
      <summary>Các bước đã chạy</summary>
      <ul className="bullet-list">{reply.tool_runs?.map((step) =>
        <li key={step}>{TOOL_LABELS[step] ?? step}</li>
      )}</ul>
    </details>}
    {reply.model_usage && <details className="details copilot-response-details">
      <summary>Sử dụng AI và dữ liệu gửi đi</summary>
      <dl className="kv">
        <dt>Model</dt><dd>{reply.model_usage.model}</dd>
        <dt>Token đầu vào</dt><dd>{reply.model_usage.input_tokens ?? "Provider chưa báo"}</dd>
        <dt>Token đầu ra</dt><dd>{reply.model_usage.output_tokens ?? "Provider chưa báo"}
          {reply.model_usage.output_limit_tokens != null && <small> · giới hạn {reply.model_usage.output_limit_tokens}</small>}
        </dd>
        <dt>Token đầu vào từ cache</dt><dd>{reply.model_usage.cached_input_tokens ?? "Provider chưa báo"}</dd>
        <dt>Kích thước prompt</dt><dd>{reply.model_usage.prompt_bytes.toLocaleString("vi-VN")} byte</dd>
      </dl>
      <p className="muted small">
        Câu hỏi đã che thông tin nhận diện, {reply.model_usage.candidate_count} khoản thu ứng viên,
        {" "}{reply.model_usage.policy_excerpt_count} trích đoạn quy tắc
        {reply.model_usage.includes_previous_scenario ? " và một kịch bản trước của cùng hồ sơ" : ""}.
      </p>
    </details>}
  </div>;
}
