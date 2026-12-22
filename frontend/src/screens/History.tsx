import { useEffect, useState } from "react";
import { api, CustomerAdvisory, fmtDate, ReviewRevision, ReviewSession, ReviewSnapshot } from "../api";
import Drawer from "../components/Drawer";
import { EmptyState, ErrorNotice, Money, Spinner, useRequestGuard } from "../components/ui";
import { AUDIT_ACTION, DECISION, labelOf, REVIEW_STATUS, textOf } from "../labels";

type RecordView = { session: ReviewSession; revision: ReviewRevision; key: string };
export const snapshotRows: [string, (snapshot: ReviewSnapshot) => React.ReactNode][] = [
  ["Nhu cầu vốn 26 tuần", (s) => <Money value={s.funding_need_vnd} />],
  ["Vùng đệm an toàn", (s) => <Money value={s.safety_buffer_vnd} />],
  ["Hướng tư vấn", (s) => s.decision ? labelOf(DECISION, s.decision).label : "—"],
  ["Sản phẩm", (s) => s.product_id ?? "—"],
  ["Số tiền", (s) => <Money value={s.amount_vnd} />],
  ["Chi phí ước tính", (s) => <Money value={s.estimated_cost_vnd} />],
  ["Ngày trả dự kiến", (s) => fmtDate(s.payoff_date)],
  ["Kiểm tra nguồn trả", (s) => s.ready === null ? "—" : s.ready ? "Đạt kiểm tra" : "Cần rà soát"],
  ["Khoản thu mô phỏng", (s) => s.invoice_id ? `${s.invoice_id} · +${s.delay_days} ngày` : "—"],
  ["Ngày thu mô phỏng", (s) => s.revised_collection_date ? `${fmtDate(s.original_collection_date)} → ${fmtDate(s.revised_collection_date)}` : "—"],
  ["Biện pháp phi tín dụng", (s) => s.non_credit_actions.join(" · ") || "—"],
  ["Chứng từ còn thiếu", (s) => s.missing_documents.join(" · ") || "—"],
];

export function SnapshotComparison({ left, right, labels }: {
  left: ReviewSnapshot; right: ReviewSnapshot; labels: [string, string];
}) {
  return <div className="table-wrap"><table className="table">
    <thead><tr><th>Chỉ tiêu</th><th>{labels[0]}</th><th>{labels[1]}</th></tr></thead>
    <tbody>{snapshotRows.map(([label, render]) => <tr key={label}><th scope="row">{label}</th>
      <td>{render(left)}</td><td>{render(right)}</td></tr>)}</tbody>
  </table></div>;
}

export default function History({ smeId, canDraft, reviewDirty, target, pendingOnly, onOpenReview }: {
  smeId: string; canDraft: boolean; reviewDirty: boolean; target: string | null;
  pendingOnly: boolean;
  onOpenReview: (id: string, snapshot?: ReviewSnapshot) => void;
}) {
  const [sessions, setSessions] = useState<ReviewSession[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(pendingOnly ? "in_review" : "all");
  const [date, setDate] = useState("");
  const [only, setOnly] = useState<string | null>(target);
  const [selected, setSelected] = useState<string[]>([]);
  const [active, setActive] = useState<RecordView | null>(null);
  const [advisory, setAdvisory] = useState<CustomerAdvisory | null>(null);
  const guard = useRequestGuard();
  useEffect(() => {
    let mounted = true;
    void api.listSessions(smeId).then((data) => { if (mounted) setSessions(data); })
      .catch((failure: unknown) => { if (mounted) setError(failure); })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; guard.cancel(); };
  }, [smeId, guard.cancel]);
  useEffect(() => { setOnly(target); }, [target]);
  useEffect(() => { setStatus(pendingOnly ? "in_review" : "all"); }, [pendingOnly]);

  const rows = sessions.flatMap((session) => [...session.revisions].reverse().map((revision) => ({
    session, revision, key: `${session.session_id}@${revision.revision_no}`,
  })));
  const visible = rows.filter(({ session, revision, key }) =>
    (!only || key === only || session.session_id === only) &&
    (status === "all" || session.status === status) && (!date || revision.created_at.slice(0, 10) >= date)
    && (status !== "in_review" || !pendingOnly || revision.revision_no === session.current_revision));
  const compare = selected.flatMap((key) => rows.filter((row) => row.key === key));
  const wasPublished = active?.session.audit_trail.some(
    (entry) => entry.action === "publish" && entry.revision_no === active.revision.revision_no,
  );

  const inspect = (row: RecordView) => {
    guard.cancel();
    setError(null); setAdvisory(null); setBusy(false); setActive(row);
  };
  const viewPublished = async (row: RecordView) => {
    const ticket = guard.next();
    setBusy(true); setError(null);
    try {
      const data = await api.getCustomerAdvisory(row.session.session_id, smeId, "published", row.revision.revision_no);
      if (guard.isCurrent(ticket)) setAdvisory(data);
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(false); }
  };
  const fork = async (row: RecordView) => {
    if (reviewDirty || busy) return;
    const snapshot = row.revision.snapshot;
    const scenario = snapshot.invoice_id && snapshot.delay_days
      ? { invoice_id: snapshot.invoice_id, delay_days: snapshot.delay_days } : null;
    const ticket = guard.next();
    setBusy(true); setError(null);
    try {
      const draft = await api.createSession(smeId, "rm_demo", scenario, snapshot.non_credit);
      if (guard.isCurrent(ticket)) onOpenReview(draft.session_id, snapshot);
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(false); }
  };
  return <section className="screen">
    <header className="screen-header"><div><h2>{pendingOnly ? "Phiên chờ duyệt" : "Lịch sử tư vấn & nhật ký"}</h2>
      <p className="muted">{pendingOnly ? "Mở bản hiện tại để kiểm tra và phản hồi cho RM." : "Mở bản đã chốt, so sánh phiên bản và kiểm tra ai đã thay đổi hồ sơ."}</p></div></header>
    {error !== null && !active && <ErrorNotice error={error} />}
    {loading && <Spinner label="Đang tải lịch sử…" />}
    {!loading && !sessions.length && error === null && <EmptyState title="Hồ sơ chưa có phiên tư vấn" />}
    {!!sessions.length && <div className="card">
      <div className="workspace-form">
        <label>Trạng thái phiên<select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="all">Tất cả</option>{Object.entries(REVIEW_STATUS).map(([key, def]) =>
            <option value={key} key={key}>{def.label}</option>)}
        </select></label>
        <label>Từ ngày (UTC)<input type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>
        {only && <button type="button" className="btn-secondary" onClick={() => setOnly(null)}>Hiện tất cả phiên</button>}
      </div>
      <p className="small muted">Chọn tối đa hai bản để so sánh. Đã chọn {selected.length}/2.</p>
      <div className="table-wrap"><table className="table">
        <thead><tr><th>So sánh</th><th>Phiên tư vấn</th><th>Phiên bản</th><th>Người lưu</th><th>Thời gian</th><th>Trạng thái phiên</th><th>Chi tiết</th></tr></thead>
        <tbody>{visible.map((row) => <tr key={row.key}>
          <td><input type="checkbox" aria-label={`So sánh ${row.key}`} checked={selected.includes(row.key)}
            disabled={!selected.includes(row.key) && selected.length >= 2}
            onChange={(event) => setSelected((current) => event.target.checked ? [...current, row.key] : current.filter((key) => key !== row.key))} /></td>
          <td>{row.session.session_id}</td><td>Bản {row.revision.revision_no}
            {row.session.audit_trail.some((entry) => entry.action === "publish" && entry.revision_no === row.revision.revision_no) && <span className="badge ok">Đã chốt</span>}</td>
          <td>{row.revision.created_by}</td><td>{fmtDate(row.revision.created_at)}</td>
          <td>{labelOf(REVIEW_STATUS, row.session.status).label}</td>
          <td>{!canDraft && row.session.status === "in_review" && row.revision.revision_no === row.session.current_revision
            ? <button type="button" className="btn-sm" onClick={() => onOpenReview(row.session.session_id, row.revision.snapshot)}>Mở phiên duyệt</button>
            : <button type="button" className="btn-secondary btn-sm" onClick={() => inspect(row)} aria-label={`Chi tiết ${row.key}`}>Chi tiết</button>}</td>
        </tr>)}</tbody>
      </table></div>
      {!visible.length && <p className="muted">Không có phiên bản nào khớp với bộ lọc.</p>}
    </div>}
    {compare.length === 2 && <div className="card"><h3>So sánh hai phiên bản</h3>
      <SnapshotComparison left={compare[0].revision.snapshot} right={compare[1].revision.snapshot} labels={[compare[0].key, compare[1].key]} />
      {compare[1].revision.note && <p className="muted small">Ghi chú ở bản thứ hai · {compare[1].revision.note}</p>}
    </div>}
    {active && <Drawer title={`Phiên bản ${active.revision.revision_no} · ${active.session.session_id}`} onClose={() => { guard.cancel(); setActive(null); }}>
      <dl className="drawer-facts">{snapshotRows.map(([label, render]) => <div key={label}><dt>{label}</dt><dd>{render(active.revision.snapshot)}</dd></div>)}</dl>
      {active.revision.note && <p>Ghi chú · {active.revision.note}</p>}
      <h3>Nhật ký phiên bản</h3>
      <ul className="item-list compact">{active.session.audit_trail.filter((entry) => entry.revision_no === active.revision.revision_no).map((entry, index) =>
        <li key={index}><strong>{textOf(AUDIT_ACTION, entry.action)}</strong> · {entry.actor} · {fmtDate(entry.created_at)}{entry.reason && <div>{entry.reason}</div>}</li>)}</ul>
      {error !== null && <ErrorNotice error={error} />}
      <div className="actions">
        {active.revision.revision_no === active.session.current_revision && <button type="button" className="btn-secondary" disabled={busy || reviewDirty} onClick={() => onOpenReview(active.session.session_id, active.revision.snapshot)}>Mở phiên hiện tại</button>}
        {wasPublished && <button type="button" className="btn-secondary" disabled={busy} onClick={() => void viewPublished(active)}>Mở bản đã chốt</button>}
        {canDraft && <button type="button" disabled={busy || reviewDirty} onClick={() => void fork(active)}>Tạo nháp từ giả định</button>}
      </div>
      {reviewDirty && <p className="muted small">Lưu phần đang sửa trong RM duyệt trước khi đổi phiên.</p>}
      {canDraft && <p className="muted small">Nháp mới chạy lại giả định đã lưu. Số tiền sửa tay và quyết định duyệt cần được xác nhận lại.</p>}
      {advisory && <div className="card" aria-live="polite">
        <h3>Bản tư vấn đã chốt · Bản {advisory.exported_revision_no}</h3>
        <p>{advisory.decision_rationale ?? labelOf(DECISION, advisory.decision).label}</p>
        <p>Người chốt {advisory.published_by} · {fmtDate(advisory.published_at)}</p>
        <dl className="drawer-facts">
          <div><dt>Nhu cầu vốn</dt><dd><Money value={advisory.funding_need_26w_vnd} /></dd></div>
          <div><dt>Phương án</dt><dd>{advisory.recommended_product?.ten_san_pham ?? "—"}</dd></div>
          <div><dt>Số tiền và chi phí</dt><dd><Money value={advisory.recommended_product?.amount_vnd} /> · <Money value={advisory.recommended_product?.estimated_cost_vnd} /></dd></div>
          <div><dt>Ngày trả dự kiến</dt><dd>{fmtDate(advisory.recommended_product?.payoff_date)}</dd></div>
          <div><dt>Nguồn trả</dt><dd>{advisory.repayment_sources.map((source) => `${source.record_id} · ${fmtDate(source.expected_date)}`).join(", ") || "—"}</dd></div>
        </dl>
        {advisory.rm_note && <p>{advisory.rm_note}</p>}
      </div>}
    </Drawer>}
  </section>;
}
