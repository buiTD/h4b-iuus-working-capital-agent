import { FormEvent, useEffect, useState } from "react";
import { Analysis, api, EventKind, fmtDate, MonitoringEvent, WorkspaceAlert } from "../api";
import Drawer from "../components/Drawer";
import { EmptyState, ErrorNotice, Money, Spinner, useRequestGuard } from "../components/ui";
import { SnapshotComparison } from "./History";

const EVENTS: Record<EventKind, string> = {
  invoice_delayed: "Hóa đơn thu chậm",
  payment_received: "Khách hàng đã thanh toán",
  unexpected_expense: "Chi phí phát sinh",
  revenue_decline: "Dòng thu sụt giảm",
  credit_changed: "Thông tin CIC thay đổi",
  document_expired: "Chứng từ hết hạn",
  consent_revoked: "Thu hồi quyền truy cập",
};
const SEVERITY = {
  critical: ["danger", "Cần xem ngay"],
  high: ["danger", "Ảnh hưởng điều kiện vay"],
  medium: ["warn", "Cần đối chiếu lại"],
  low: ["info", "Thông tin bổ sung"],
} as const;

function describe(event: MonitoringEvent): string {
  if (event.kind === "invoice_delayed") return `${event.invoice_id} · Chậm ${event.delay_days} ngày kể từ lịch gốc`;
  if (event.kind === "payment_received") return `${event.invoice_id} · Chuyển khoản thu sang đầu kỳ dự báo`;
  if (event.kind === "unexpected_expense") return `Chi thêm ${event.amount_vnd?.toLocaleString("vi-VN")} đ ở tuần ${event.week}`;
  if (event.kind === "revenue_decline") return `Giảm ${event.percent}% dòng thu dự kiến ở tuần ${event.week}`;
  if (event.kind === "credit_changed") return `Đối chiếu lại điều kiện với CIC nhóm ${event.credit_group}`;
  if (event.kind === "document_expired") return `Cập nhật chứng từ ${event.document_code}`;
  return "Quyền truy cập hồ sơ đã được thu hồi.";
}

export default function Alerts({ smeId, canManage, target, onHistory, onRevoke, onRecheck }: {
  smeId: string; canManage: boolean; target: string | null;
  onHistory: (reference: string) => void; onRevoke: () => void;
  onRecheck: (draft?: { invoiceId: string | null; days: number }) => void;
}) {
  const [items, setItems] = useState<WorkspaceAlert[]>([]);
  const [analysis, setAnalysis] = useState<Analysis>();
  const [active, setActive] = useState<WorkspaceAlert | null>(null);
  const [form, setForm] = useState(false);
  const [kind, setKind] = useState<EventKind>("invoice_delayed");
  const [invoice, setInvoice] = useState("");
  const [days, setDays] = useState(14);
  const [amount, setAmount] = useState(100_000_000);
  const [week, setWeek] = useState(1);
  const [percent, setPercent] = useState(20);
  const [group, setGroup] = useState(3);
  const [document, setDocument] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [showResolved, setShowResolved] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const guard = useRequestGuard();

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setItems([]);
    setActive(null);
    void api.workspaceAlerts(smeId, controller.signal).then((alerts) => {
      if (controller.signal.aborted) return;
      setItems(alerts);
      setActive(alerts.find(({ alert_id }) => alert_id === target) ?? null);
    }).catch((failure: unknown) => { if (!controller.signal.aborted) setError(failure); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => { controller.abort(); guard.cancel(); };
  }, [smeId, target, refresh, guard.cancel]);

  const openForm = async () => {
    setError(null);
    setForm(true);
    if (analysis) return;
    const ticket = guard.next();
    setBusy(true);
    try {
      const result = await api.analyze(smeId);
      if (!guard.isCurrent(ticket)) return;
      setAnalysis(result);
      setInvoice(result.stress_candidates[0]?.record_id ?? "");
      setDocument(result.checklist?.find((item) => !item.missing)?.ma_ho_so ?? "");
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(false); }
  };
  const run = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || (kind === "consent_revoked" && !confirm)) return;
    const payload: MonitoringEvent = { kind };
    if (kind === "invoice_delayed" || kind === "payment_received") payload.invoice_id = invoice;
    if (kind === "invoice_delayed") payload.delay_days = days;
    if (kind === "unexpected_expense" || kind === "revenue_decline") payload.week = week;
    if (kind === "unexpected_expense") payload.amount_vnd = amount;
    if (kind === "revenue_decline") payload.percent = percent;
    if (kind === "credit_changed") payload.credit_group = group;
    if (kind === "document_expired") payload.document_code = document;
    const ticket = guard.next();
    setBusy(true); setError(null);
    try {
      const alert = await api.simulateEvent(smeId, payload);
      if (!guard.isCurrent(ticket)) return;
      if (kind === "consent_revoked") { onRevoke(); return; }
      setItems((previous) => [alert, ...previous]);
      setForm(false); setActive(alert);
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(false); }
  };
  const acknowledge = async (alert: WorkspaceAlert) => {
    if (busy) return;
    const ticket = guard.next();
    setBusy(true); setError(null);
    try {
      const updated = await api.acknowledgeAlert(smeId, alert.alert_id);
      if (guard.isCurrent(ticket)) {
        setItems((previous) => previous.map((item) => item.alert_id === updated.alert_id ? updated : item));
        setActive(updated);
      }
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(false); }
  };
  const visible = items.filter((alert) => showResolved || !alert.resolved_at);
  return <section className="screen">
    <header className="screen-header"><div><h2>Cảnh báo thay đổi</h2>
      <p className="muted">{canManage ? "Mô phỏng sự kiện và xem chênh lệch dòng tiền của hồ sơ." : "Xem các thay đổi có thể ảnh hưởng đến bản tư vấn đang duyệt."}</p></div>
      {canManage && <button type="button" disabled={loading} onClick={() => void openForm()}>Mô phỏng sự kiện</button>}</header>
    {error !== null && !form && !active && <div className="card"><ErrorNotice error={error} />
      <button type="button" className="btn-secondary" onClick={() => setRefresh((value) => value + 1)}>Tải lại cảnh báo</button>
    </div>}
    {loading && <div className="card workspace-load-panel" aria-busy="true">
      <Spinner label="Đang tải cảnh báo…" />
      <div className="workspace-loading-rows" aria-hidden="true"><span /><span /></div>
    </div>}
    <label className="inline-check"><input type="checkbox" checked={showResolved} onChange={(event) => setShowResolved(event.target.checked)} /> Hiện cảnh báo đã xử lý</label>
    {!loading && error === null && !visible.length && <EmptyState title="Chưa có cảnh báo cần xem" />}
    {visible.map((alert) => <article className="card workspace-alert" key={alert.alert_id}>
      <div><span className={`badge ${alert.resolved_at ? "ok" : SEVERITY[alert.severity][0]}`}>{alert.resolved_at ? "Đã xử lý" : SEVERITY[alert.severity][1]}</span>
        <h3>{EVENTS[alert.event.kind]}</h3><p>{alert.explanation}</p>
        <span className="small muted">{fmtDate(alert.created_at)} · Sự kiện mô phỏng</span></div>
      <button type="button" className="btn-secondary" onClick={() => { setError(null); setActive(alert); }}>So sánh thay đổi</button>
    </article>)}
    {form && <Drawer title="Mô phỏng sự kiện" onClose={() => { if (!busy) { setForm(false); setError(null); } }}>
      <p className="muted">Dữ liệu gốc BTC được giữ nguyên. Kết quả chỉ dùng để đánh giá tiếp.</p>
      <form className="workspace-form stacked" onSubmit={run}>
        <label>Sự kiện<select value={kind} onChange={(event) => { setKind(event.target.value as EventKind); setConfirm(false); }}>
          {Object.entries(EVENTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        {(kind === "invoice_delayed" || kind === "payment_received") && <label>Khoản phải thu<select value={invoice} onChange={(event) => setInvoice(event.target.value)} required>
          <option value="">Chọn khoản thu</option>
          {analysis?.stress_candidates.map((item) => <option key={item.record_id} value={item.record_id}>{item.record_id} · {fmtDate(item.expected_date)}</option>)}
        </select></label>}
        {kind === "invoice_delayed" && <label>Số ngày thu chậm<input type="number" min={1} max={28} value={days} onChange={(event) => setDays(event.target.valueAsNumber || 0)} required /></label>}
        {(kind === "unexpected_expense" || kind === "revenue_decline") && <label>Tuần dự báo<input type="number" min={1} max={26} value={week} onChange={(event) => setWeek(event.target.valueAsNumber || 0)} required /></label>}
        {kind === "unexpected_expense" && <label>Số tiền chi thêm (đ)<input type="number" min={1} max={100_000_000_000} value={amount} onChange={(event) => setAmount(event.target.valueAsNumber || 0)} required /></label>}
        {kind === "revenue_decline" && <label>Tỷ lệ giảm dòng thu (%)<input type="number" min={1} max={100} value={percent} onChange={(event) => setPercent(event.target.valueAsNumber || 0)} required /></label>}
        {kind === "credit_changed" && <label>Nhóm nợ CIC mới<input type="number" min={1} max={5} value={group} onChange={(event) => setGroup(event.target.valueAsNumber || 0)} required /></label>}
        {kind === "document_expired" && <label>Chứng từ đang có<select value={document} onChange={(event) => setDocument(event.target.value)} required>
          <option value="">Chọn chứng từ</option>
          {analysis?.checklist?.filter((item) => !item.missing).map((item) => <option key={item.ma_ho_so} value={item.ma_ho_so}>{item.ten_ho_so}</option>)}
        </select></label>}
        {kind === "consent_revoked" && <label className="inline-check"><input type="checkbox" checked={confirm} onChange={(event) => setConfirm(event.target.checked)} required /> Xác nhận khóa quyền truy cập hồ sơ trên ứng dụng.</label>}
        {error !== null && <ErrorNotice error={error} />}
        <button disabled={busy}>{busy ? "Đang xử lý…" : "Chạy mô phỏng"}</button>
      </form>
    </Drawer>}
    {active && !form && <Drawer title={EVENTS[active.event.kind]} onClose={() => { if (!busy) { setActive(null); setError(null); } }}>
      <p>{describe(active.event)}</p>
      <p>{active.explanation}</p>
      {active.before && active.after && <>
        <p className="small muted">Chênh nhu cầu vốn <Money value={active.funding_delta_vnd} /> · Chênh chi phí <Money value={active.cost_delta_vnd} /></p>
        {active.prior_amount_shortfall_vnd != null && <p>
          <strong>Vốn còn thiếu nếu giữ số tiền cũ <Money value={active.prior_amount_shortfall_vnd} /></strong>
          {active.after.ready && <>. Có phương án đã tính lại để RM xem xét.</>}
        </p>}
        <SnapshotComparison left={active.before} right={active.after} labels={[active.baseline_session ? "Bản đã chốt" : "Dữ liệu gốc", "Sau mô phỏng"]} />
      </>}
      {active.resolved_at && <p className="muted small">Đã xác nhận bởi {active.resolved_by} · {fmtDate(active.resolved_at)}</p>}
      {error !== null && <ErrorNotice error={error} />}
      <div className="actions">
        {active.baseline_session && <button type="button" className="btn-secondary" onClick={() => onHistory(`${active.baseline_session}@${active.baseline_revision}`)}>Xem bản đã chốt</button>}
        {active.event.kind !== "consent_revoked" && <button type="button" className="btn-secondary" onClick={() => onRecheck(
          active.event.kind === "invoice_delayed" && active.event.invoice_id && active.event.delay_days
            ? { invoiceId: active.event.invoice_id, days: active.event.delay_days } : undefined,
        )}>Mở bước đánh giá lại</button>}
        {canManage && !active.resolved_at && <button type="button" disabled={busy} onClick={() => void acknowledge(active)}>Xác nhận đã xử lý</button>}
      </div>
    </Drawer>}
  </section>;
}
