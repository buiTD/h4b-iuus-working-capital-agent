import { useEffect, useState } from "react";
import { api, CustomerAdvisory, fmtVnd, ReviewSession } from "../api";

interface Props {
  smeId: string;
  sessionId: string | null;
  onSession: (id: string | null) => void;
}

export default function Review({ smeId, sessionId, onSession }: Props) {
  const [session, setSession] = useState<ReviewSession | null>(null);
  const [advisory, setAdvisory] = useState<CustomerAdvisory | null>(null);
  const [actor, setActor] = useState("rm_demo");
  const [reason, setReason] = useState("");
  const [editAmount, setEditAmount] = useState("");
  const [editNote, setEditNote] = useState("");
  const [scenarioInvoice, setScenarioInvoice] = useState("");
  const [scenarioDelay, setScenarioDelay] = useState("14");
  const [scenarioReason, setScenarioReason] = useState("");
  const [error, setError] = useState("");

  // Reset cached session/advisory when switching SME profiles to prevent cross-customer leakage.
  useEffect(() => {
    setSession(null);
    setAdvisory(null);
    setError("");
    setReason("");
    setEditAmount("");
    setEditNote("");
    setScenarioInvoice("");
    setScenarioReason("");
  }, [smeId]);

  const refresh = async (id: string) => {
    setError("");
    try {
      setSession(await api.getSession(id, smeId));
    } catch (e) {
      setError(String(e));
    }
  };

  const wrap = (fn: () => Promise<ReviewSession>) => async () => {
    setError("");
    setAdvisory(null);
    try {
      const s = await fn();
      setSession(s);
      onSession(s.session_id);
    } catch (e) {
      setError(String(e));
    }
  };

  const create = wrap(() => api.createSession(smeId, actor));
  const act = (action: string) =>
    wrap(() => api.act(sessionId!, action, actor, reason, smeId));
  const edit = wrap(() =>
    api.editSession(
      sessionId!,
      actor,
      editNote,
      editAmount ? Number(editAmount) : null,
      null,
      smeId,
    ),
  );
  const applyScenario = wrap(() =>
    api.changeScenario(
      sessionId!,
      actor,
      scenarioInvoice.trim() || null,
      scenarioInvoice.trim() ? Number(scenarioDelay || 14) : null,
      scenarioReason,
      smeId,
    ),
  );

  const loadAdvisory = async () => {
    if (!sessionId) return;
    setError("");
    try {
      setAdvisory(await api.getCustomerAdvisory(sessionId, smeId));
    } catch (e) {
      setAdvisory(null);
      setError(String(e));
    }
  };

  return (
    <section>
      <h2>RM Review & Approve (Human-in-the-loop)</h2>
      <div className="card">
        <label>
          RM thực hiện: <input value={actor} onChange={(e) => setActor(e.target.value)} />
        </label>
        <button onClick={create}>Tạo phiên review từ phân tích hiện tại</button>
        {sessionId && (
          <button onClick={() => refresh(sessionId)}>Tải lại phiên {sessionId}</button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {session && (
        <>
          <div className="card highlight">
            <h3>
              Phiên {session.session_id} —{" "}
              <span className={`badge status-${session.status}`}>{session.status}</span> —
              Revision {session.current_revision}
              {session.approved_revision
                ? ` (đã duyệt rev ${session.approved_revision})`
                : ""}
              {session.published_revision
                ? ` (đã xuất bản rev ${session.published_revision})`
                : ""}
            </h3>
            {session.current_payload.scenario && (
              <p>
                Kịch bản stress đang áp dụng:{" "}
                <strong>
                  {session.current_payload.scenario.invoice_id} chậm{" "}
                  {session.current_payload.scenario.delay_days} ngày
                </strong>
              </p>
            )}
            {session.current_payload.analysis?.top_option && (
              <p>
                Phương án trong phiên:{" "}
                {session.current_payload.analysis.top_option.ma_san_pham} —{" "}
                {fmtVnd(
                  session.current_payload.overrides?.amount_vnd ??
                    session.current_payload.analysis.top_option.amount_vnd,
                )}
                {session.current_payload.overrides?.amount_vnd
                  ? ` (RM chỉnh từ ${fmtVnd(
                      session.current_payload.analysis.top_option.amount_vnd,
                    )})`
                  : ""}
              </p>
            )}
            <div className="chat-row">
              <button onClick={act("submit")}>Submit review</button>
              <button onClick={act("approve")}>Approve</button>
              <button onClick={act("publish")}>Publish cho SME</button>
              <button onClick={loadAdvisory}>Xem bản tư vấn khách hàng</button>
            </div>
            <div className="chat-row">
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Lý do return (bắt buộc)"
              />
              <button onClick={act("return")}>Return</button>
            </div>
            <div className="chat-row">
              <input
                value={editAmount}
                onChange={(e) => setEditAmount(e.target.value)}
                placeholder="Số tiền RM chỉnh (VND)"
              />
              <input
                value={editNote}
                onChange={(e) => setEditNote(e.target.value)}
                placeholder="Ghi chú chỉnh sửa"
              />
              <button onClick={edit}>Edit → revision mới (reset draft)</button>
            </div>
            <div className="chat-row">
              <input
                value={scenarioInvoice}
                onChange={(e) => setScenarioInvoice(e.target.value)}
                placeholder="Mã hóa đơn stress (để trống = baseline)"
              />
              <input
                value={scenarioDelay}
                onChange={(e) => setScenarioDelay(e.target.value)}
                placeholder="Số ngày chậm (1-28)"
              />
              <input
                value={scenarioReason}
                onChange={(e) => setScenarioReason(e.target.value)}
                placeholder="Lý do đổi kịch bản"
              />
              <button onClick={applyScenario}>Đổi kịch bản → duyệt lại</button>
            </div>
          </div>
          {advisory && (
            <div className="card">
              <h3>
                Bản tư vấn khách hàng — {advisory.sme_id} (Rev{" "}
                {advisory.exported_revision_no} · {advisory.status})
              </h3>
              <p>
                Quyết định: <strong>{advisory.decision}</strong> · Nhu cầu 26w:{" "}
                {fmtVnd(advisory.funding_need_26w_vnd)} (Deficit:{" "}
                {fmtVnd(advisory.factual_deficit_vnd)} · Buffer:{" "}
                {fmtVnd(advisory.safety_buffer_vnd)})
              </p>
              {advisory.recommended_product && (
                <p>
                  Sản phẩm đề xuất: {advisory.recommended_product.ma_san_pham} —{" "}
                  {fmtVnd(advisory.recommended_product.amount_vnd)}
                </p>
              )}
              {advisory.rm_note && <p>Ghi chú RM: {advisory.rm_note}</p>}
              {advisory.missing_documents.length > 0 && (
                <p>Hồ sơ còn thiếu: {advisory.missing_documents.join("; ")}</p>
              )}
              <p className="subtitle">{advisory.disclaimer}</p>
            </div>
          )}
          <h3>Audit trail</h3>
          <table>
            <thead>
              <tr>
                <th>Thời điểm</th>
                <th>Người thực hiện</th>
                <th>Hành động</th>
                <th>Revision</th>
                <th>Lý do</th>
              </tr>
            </thead>
            <tbody>
              {session.audit_trail.map((a, i) => (
                <tr key={i}>
                  <td>{a.created_at}</td>
                  <td>{a.actor}</td>
                  <td>{a.action}</td>
                  <td>{a.revision_no}</td>
                  <td>{a.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
