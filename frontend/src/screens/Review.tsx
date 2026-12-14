import { useState } from "react";
import { api, fmtVnd, ReviewSession } from "../api";

interface Props {
  smeId: string;
  sessionId: string | null;
  onSession: (id: string | null) => void;
}

export default function Review({ smeId, sessionId, onSession }: Props) {
  const [session, setSession] = useState<ReviewSession | null>(null);
  const [actor, setActor] = useState("rm_demo");
  const [reason, setReason] = useState("");
  const [editAmount, setEditAmount] = useState("");
  const [editNote, setEditNote] = useState("");
  const [error, setError] = useState("");

  const refresh = async (id: string) => {
    setSession(await api.getSession(id));
  };

  const wrap = (fn: () => Promise<ReviewSession>) => async () => {
    setError("");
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
    wrap(() => api.act(sessionId!, action, actor, reason));
  const edit = wrap(() =>
    api.editSession(
      sessionId!,
      actor,
      editNote,
      editAmount ? Number(editAmount) : null,
      null,
    ),
  );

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
              {session.published_revision
                ? ` (đã xuất bản revision ${session.published_revision})`
                : ""}
            </h3>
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
              <button onClick={edit}>Edit → revision mới</button>
            </div>
          </div>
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
