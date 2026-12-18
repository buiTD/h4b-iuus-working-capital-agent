import { useEffect, useState } from "react";
import { api, CustomerAdvisory, fmtDate, ReviewSession } from "../api";
import { AUDIT_ACTION, DECISION, labelOf, REVIEW_STATUS, textOf } from "../labels";
import {
  EmptyState,
  ErrorNotice,
  LabelBadge,
  Metric,
  Money,
  Notice,
  ScreenHeader,
  Spinner,
} from "../components/ui";

interface Props {
  smeId: string;
  sessionId: string | null;
  onSession: (id: string | null) => void;
  onGoConsent: () => void;
  scenarioDraft: { invoice_id: string; delay_days: number } | null;
  onPublished: () => void;
  onDirtyChange: (dirty: boolean) => void;
}

type Status = ReviewSession["status"];

const PIPELINE: { status: Status; label: string }[] = [
  { status: "draft", label: "Bản nháp" },
  { status: "in_review", label: "Chờ duyệt" },
  { status: "approved", label: "Đã duyệt" },
  { status: "published", label: "Đã gửi KH" },
];

// Mirrors backend/app/review/store.py::_ALLOWED_TRANSITIONS so buttons are only enabled when valid.
const CAN: Record<string, Status[]> = {
  submit: ["draft", "returned"],
  approve: ["in_review"],
  return: ["in_review"],
  publish: ["approved"],
  edit: ["draft", "returned", "approved", "published"],
  advisory: ["approved", "published"],
};

function Pipeline({ status }: { status: Status }) {
  const current = status === "returned" ? 0 : PIPELINE.findIndex((p) => p.status === status);
  return (
    <ol className="pipeline">
      {PIPELINE.map((p, i) => (
        <li key={p.status} className={i < current ? "done" : i === current ? "active" : ""}>
          <span className="pipe-dot">{i < current ? "✓" : i + 1}</span>
          <span>{i === 0 && status === "returned" ? "Bị trả lại" : p.label}</span>
        </li>
      ))}
    </ol>
  );
}

export default function Review({ smeId, sessionId, onSession, onGoConsent, scenarioDraft, onPublished, onDirtyChange }: Props) {
  const [session, setSession] = useState<ReviewSession | null>(null);
  const [advisory, setAdvisory] = useState<CustomerAdvisory | null>(null);
  const [actor, setActor] = useState("rm_demo");
  const [reason, setReason] = useState("");
  const [editAmount, setEditAmount] = useState("");
  const [editNote, setEditNote] = useState("");
  const [scenarioInvoice, setScenarioInvoice] = useState("");
  const [scenarioDelay, setScenarioDelay] = useState("14");
  const [scenarioReason, setScenarioReason] = useState("");
  const [scenarioDirty, setScenarioDirty] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState("");
  const [toast, setToast] = useState("");

  // Reset cached session/advisory when switching SME profiles to prevent cross-customer leakage.
  useEffect(() => {
    setSession(null);
    setAdvisory(null);
    setError(null);
    setReason("");
    setEditAmount("");
    setEditNote("");
    setScenarioInvoice("");
    setScenarioReason("");
    setToast("");
  }, [smeId]);

  useEffect(() => {
    if (!scenarioDraft) return;
    setScenarioInvoice(scenarioDraft.invoice_id);
    setScenarioDelay(String(scenarioDraft.delay_days));
  }, [scenarioDraft]);

  const refresh = async (id: string) => {
    setError(null);
    setBusy("refresh");
    try {
      setSession(await api.getSession(id, smeId));
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  };

  useEffect(() => {
    if (sessionId && !session) void refresh(sessionId);
  }, [sessionId]);

  const wrap = (key: string, done: string, fn: () => Promise<ReviewSession>) => async () => {
    setError(null);
    setAdvisory(null);
    setToast("");
    setBusy(key);
    try {
      const s = await fn();
      setSession(s);
      onSession(s.session_id);
      if (s.status === "published") onPublished();
      setToast(done);
      if (key === "return") setReason("");
      if (key === "edit") {
        setEditAmount("");
        setEditNote("");
      }
      if (key === "scenario") { setScenarioReason(""); setScenarioDirty(false); }
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  };

  const actorName = actor.trim();
  const sid = session?.session_id ?? sessionId ?? "";
  const create = wrap("create", "Đã tạo phiên review mới.", () => api.createSession(smeId, actorName, scenarioDraft));
  const act = (action: string, done: string) =>
    wrap(action, done, () => api.act(sid, action, actorName, reason, smeId));
  const amountValue = editAmount.replace(/[^\d]/g, "");
  // The backend replaces overrides on every edit, so keep an earlier RM amount unless a new one is typed.
  const keepAmount = session?.current_payload.overrides?.amount_vnd ?? null;
  const edit = wrap("edit", "Đã lưu chỉnh sửa thành revision mới (về bản nháp).", () =>
    api.editSession(sid, actorName, editNote, amountValue ? Number(amountValue) : keepAmount, null, smeId),
  );
  const applyScenario = wrap("scenario", "Đã đổi kịch bản. Phiên cần được duyệt lại.", () =>
    api.changeScenario(
      sid,
      actorName,
      scenarioInvoice.trim() || null,
      scenarioInvoice.trim() ? Number(scenarioDelay || 14) : null,
      scenarioReason,
      smeId,
    ),
  );

  const loadAdvisory = async () => {
    if (!sid) return;
    setError(null);
    setBusy("advisory");
    try {
      setAdvisory(await api.getCustomerAdvisory(sid, smeId));
    } catch (e) {
      setAdvisory(null);
      setError(e);
    } finally {
      setBusy("");
    }
  };

  const status = session?.status;
  const can = (key: string) => !!status && CAN[key].includes(status) && !busy && !!actorName;
  const label = (key: string, text: string) => (busy === key ? <Spinner label="Đang xử lý..." /> : text);
  const delayNum = Number(scenarioDelay);
  const delayValid = !scenarioInvoice.trim() || (Number.isInteger(delayNum) && delayNum >= 1 && delayNum <= 28);
  const top = session?.current_payload.analysis?.top_option ?? null;
  const forecast = session?.current_payload.analysis?.forecast;
  const docs = session?.current_payload.analysis?.missing_credit_docs ?? [];
  const advisoryDecision = advisory?.decision;
  const hasLoanAdvice = advisoryDecision === "conditional_financing" || advisoryDecision === "partial_financing";
  const unsaved = Boolean(editAmount.trim() || editNote.trim() || scenarioDirty || scenarioReason.trim() || reason.trim());

  useEffect(() => {
    onDirtyChange(unsaved);
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved, onDirtyChange]);
  const overrideAmount = session?.current_payload.overrides?.amount_vnd;

  return (
    <section className="screen">
      <ScreenHeader
        step={6}
        title="RM review & phê duyệt"
        description="Con người kiểm soát cuối cùng: RM xem lại, chỉnh sửa, duyệt rồi mới gửi bản tư vấn cho khách hàng."
      />

      <div className="card">
        <div className="form-grid">
          <label className="field">
            <span>RM thực hiện</span>
            <input value={actor} onChange={(e) => setActor(e.target.value)} placeholder="Mã/tên RM" />
          </label>
          <div className="field field-actions">
            <button type="button" onClick={create} disabled={!!busy || !actorName}>
              {label("create", session ? "Tạo phiên mới" : "Tạo phiên review")}
            </button>
            {sessionId && (
              <button type="button" className="btn-secondary" onClick={() => void refresh(sessionId)} disabled={!!busy}>
                {label("refresh", "Tải lại phiên")}
              </button>
            )}
          </div>
        </div>
        {!actorName && <p className="field-error">Vui lòng nhập tên RM để thực hiện thao tác.</p>}
      </div>

      {scenarioDraft && !session && <Notice tone="info" title="Kịch bản đã chọn">{scenarioDraft.invoice_id} chậm {scenarioDraft.delay_days} ngày sẽ được đưa vào phiên mới.</Notice>}
      {toast && <div role="status"><Notice tone="ok" title={toast} /></div>}
      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}

      {!session && !busy && (
        <EmptyState title="Chưa có phiên review">
          Tạo phiên review để chốt kết quả phân tích hiện tại của {smeId} và bắt đầu quy trình duyệt.
        </EmptyState>
      )}

      {session && (
        <>
          <div className="review-workspace">
          <div className="card review-paper">
            <div className="card-head">
              <div>
                <span className="eyebrow">Phiên {session.session_id}</span>
                <h3>
                  Revision {session.current_revision}{" "}
                  <LabelBadge def={labelOf(REVIEW_STATUS, session.status)} code={session.status} />
                </h3>
                <span className="muted small">
                  {session.approved_revision ? `Đã duyệt rev ${session.approved_revision}` : "Chưa duyệt"}
                  {session.published_revision ? ` · Đã gửi rev ${session.published_revision}` : ""}
                </span>
              </div>
            </div>
            <Pipeline status={session.status} />

            <div className="metrics">
              <Metric
                label="Khuyến nghị"
                value={
                  <LabelBadge
                    def={labelOf(DECISION, session.current_payload.analysis?.decision)}
                    code={session.current_payload.analysis?.decision}
                  />
                }
              />
              <Metric
                label="Phương án trong phiên"
                value={top?.ma_san_pham ?? "—"}
                hint={top?.ten_san_pham}
              />
              <Metric
                label="Số tiền"
                value={<Money value={overrideAmount ?? top?.amount_vnd} />}
                hint={overrideAmount ? <>RM chỉnh từ <Money value={top?.amount_vnd} /></> : undefined}
                tone={overrideAmount ? "info" : "neutral"}
              />
              <Metric
                label="Kịch bản stress"
                value={
                  session.current_payload.scenario
                    ? `${session.current_payload.scenario.invoice_id} +${session.current_payload.scenario.delay_days} ngày`
                    : "Cơ sở (không stress)"
                }
              />
            </div>

            {forecast && <div className="forecast-funding">
              <div><span>Nhu cầu 26 tuần</span><strong><Money value={forecast.funding_need_26w_vnd} /></strong></div>
              <div><span>Thiếu hụt thực tế</span><strong><Money value={forecast.factual_deficit_vnd} /></strong></div>
              <div><span>Vùng đệm</span><strong><Money value={forecast.safety_buffer_vnd} /></strong></div>
            </div>}
            {top?.repayment_sources.length ? <><h4>Nguồn trả trong hồ sơ</h4>
              <ul className="item-list compact">{top.repayment_sources.map((source) => <li key={source.record_id}>
                <span>{source.record_id}</span><span>{fmtDate(source.expected_date)}</span><Money value={source.amount_vnd} />
              </li>)}</ul></> : null}
            {top?.risk_note && <Notice tone="warn" title="Rủi ro cần đối chiếu">{top.risk_note}</Notice>}
          </div>
          <aside className="card review-controls">
            <h3>Kiểm duyệt hồ sơ</h3>
            {docs.length > 0 && <div><h4>Hồ sơ còn thiếu</h4><ul className="bullet-list">{docs.map((doc, index) => <li key={index}>{doc}</li>)}</ul></div>}
            {!can("advisory") && <p className="muted small">Bản tư vấn cho khách mở sau khi phiên hiện tại được duyệt.</p>}
            <div className="action-bar">
              <button type="button" onClick={act("submit", "Đã gửi phiên đi duyệt.")} disabled={!can("submit")}>
                {label("submit", "Gửi duyệt")}
              </button>
              <button type="button" onClick={act("approve", "Đã phê duyệt phiên.")} disabled={!can("approve")}>
                {label("approve", "Phê duyệt")}
              </button>
              <button
                type="button"
                onClick={act("publish", "Đã gửi bản tư vấn cho khách hàng.")}
                disabled={!can("publish")}
              >
                {label("publish", "Gửi khách hàng")}
              </button>
              <button type="button" className="btn-secondary" onClick={() => void loadAdvisory()} disabled={!can("advisory")}>
                {label("advisory", "Xem bản tư vấn khách hàng")}
              </button>
            </div>
            {status === "in_review" && (
              <div className="inline-form">
                <label className="field grow">
                  <span>Lý do trả lại (bắt buộc)</span>
                  <input
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="VD: Cần bổ sung tờ khai thuế quý gần nhất"
                  />
                </label>
                <button
                  type="button"
                  className="btn-danger"
                  onClick={act("return", "Đã trả lại phiên để chỉnh sửa.")}
                  disabled={!can("return") || !reason.trim()}
                >
                  {label("return", "Trả lại")}
                </button>
              </div>
            )}
            {status === "in_review" && (
              <p className="muted small">Phiên đang chờ duyệt nên tạm khóa chỉnh sửa. Trả lại phiên nếu cần sửa.</p>
            )}
          </aside>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Điều chỉnh phương án</h3>
              <p className="muted small">Lưu sẽ tạo revision mới và đưa phiên về bản nháp.</p>
              <label className="field">
                <span>Số tiền RM đề xuất (VND)</span>
                <input
                  inputMode="numeric"
                  value={editAmount}
                  onChange={(e) => setEditAmount(e.target.value)}
                  placeholder={top ? `Hiện tại ${Math.round(overrideAmount ?? top.amount_vnd).toLocaleString("vi-VN")}` : "VD: 3000000000"}
                />
                {amountValue && (
                  <span className="field-hint">
                    = <Money value={Number(amountValue)} />
                  </span>
                )}
              </label>
              <label className="field">
                <span>Ghi chú</span>
                <textarea
                  rows={2}
                  value={editNote}
                  onChange={(e) => setEditNote(e.target.value)}
                  placeholder="Lý do điều chỉnh, lưu ý cho khách hàng"
                />
              </label>
              <div className="actions">
                <button type="button" onClick={edit} disabled={!can("edit") || (!amountValue && !editNote.trim())}>
                  {label("edit", "Lưu chỉnh sửa")}
                </button>
              </div>
            </div>

            <div className="card">
              <h3>Đổi kịch bản stress</h3>
              <p className="muted small">Để trống mã hóa đơn để quay về kịch bản cơ sở. Phiên sẽ cần duyệt lại.</p>
              <div className="form-grid tight">
                <label className="field">
                  <span>Mã hóa đơn</span>
                  <input
                    value={scenarioInvoice}
                    onChange={(e) => { setScenarioInvoice(e.target.value); setScenarioDirty(true); }}
                    placeholder="Để trống = cơ sở"
                  />
                </label>
                <label className="field">
                  <span>Số ngày chậm (1–28)</span>
                  <input
                    type="number"
                    min={1}
                    max={28}
                    value={scenarioDelay}
                    onChange={(e) => { setScenarioDelay(e.target.value); setScenarioDirty(true); }}
                    disabled={!scenarioInvoice.trim()}
                  />
                </label>
              </div>
              {!delayValid && <p className="field-error">Số ngày chậm phải từ 1 đến 28.</p>}
              <label className="field">
                <span>Lý do đổi kịch bản</span>
                <input
                  value={scenarioReason}
                  onChange={(e) => setScenarioReason(e.target.value)}
                  placeholder="VD: Khách hàng báo khoản thu lớn có thể về chậm"
                />
              </label>
              <div className="actions">
                <button type="button" onClick={applyScenario} disabled={!can("edit") || !delayValid}>
                  {label("scenario", "Áp dụng kịch bản")}
                </button>
              </div>
            </div>
          </div>

          {advisory && (
            <div className="card advisory">
              <div className="card-head">
                <div>
                  <span className="eyebrow">Bản tư vấn gửi khách hàng</span>
                  <h3>
                    {advisory.sme_id} · Rev {advisory.exported_revision_no}
                  </h3>
                  <span className="muted small">
                    Duyệt bởi {advisory.approved_by} lúc {fmtDate(advisory.approved_at)}
                    {advisory.published_at && ` · Gửi lúc ${fmtDate(advisory.published_at)}`}
                  </span>
                </div>
                <LabelBadge def={labelOf(REVIEW_STATUS, advisory.status)} code={advisory.status} />
              </div>
              <div className="metrics">
                <Metric
                  label="Khuyến nghị"
                  value={<LabelBadge def={labelOf(DECISION, advisory.decision)} code={advisory.decision} />}
                />
                <Metric label="Nhu cầu vốn 26 tuần" value={<Money value={advisory.funding_need_26w_vnd} />} />
                <Metric label="Thâm hụt thực tế" value={<Money value={advisory.factual_deficit_vnd} />} />
                <Metric label="Vùng đệm an toàn" value={<Money value={advisory.safety_buffer_vnd} />} />
              </div>
              {hasLoanAdvice && advisory.recommended_product && (
                <p>
                  Sản phẩm đề xuất: <strong>{advisory.recommended_product.ten_san_pham}</strong> (
                  {advisory.recommended_product.ma_san_pham}) ·{" "}
                  <strong>
                    <Money value={advisory.recommended_product.amount_vnd} />
                  </strong>
                </p>
              )}
              {advisory.recommended_product?.risk_note && !advisory.recommended_product.ready &&
                <p className="muted small">{advisory.recommended_product.risk_note}</p>}
              {hasLoanAdvice && advisory.repayment_sources.length > 0 && <><h4>Nguồn trả nợ</h4><ul className="item-list compact">
                {advisory.repayment_sources.map((source) => <li key={source.record_id}><span>{source.record_id}</span><Money value={source.amount_vnd} /></li>)}
              </ul></>}
              {advisory.rm_note && (
                <blockquote className="quote">
                  <strong>Ghi chú của RM:</strong> {advisory.rm_note}
                </blockquote>
              )}
              {advisory.missing_documents.length > 0 && (
                <Notice tone="warn" title="Hồ sơ khách hàng cần bổ sung">
                  {advisory.missing_documents.join("; ")}
                </Notice>
              )}
              <p className="muted small">{advisory.disclaimer}</p>
            </div>
          )}

          <details className="details card" open>
            <summary>Lịch sử thao tác ({session.audit_trail.length})</summary>
            <div className="table-wrap">
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Thời điểm</th>
                    <th>Người thực hiện</th>
                    <th>Thao tác</th>
                    <th className="num">Revision</th>
                    <th>Lý do / ghi chú</th>
                  </tr>
                </thead>
                <tbody>
                  {session.audit_trail.map((a, i) => (
                    <tr key={i}>
                      <td>{fmtDate(a.created_at)}</td>
                      <td>{a.actor}</td>
                      <td>{textOf(AUDIT_ACTION, a.action)}</td>
                      <td className="num">{a.revision_no}</td>
                      <td>{a.reason || <span className="muted">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </section>
  );
}
