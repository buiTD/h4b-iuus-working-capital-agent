import { FormEvent, useEffect, useState } from "react";
import { BriefcaseBusiness, ClipboardCheck, LogOut, RotateCw, Users } from "lucide-react";
import { AdvisoryCacheDashboard, api, AssignedAccount, WorkspaceIdentity } from "../api";
import { EmptyState, ErrorNotice, Metric, Spinner } from "../components/ui";
import { DEMO_PROFILES } from "../workspace";

const ROLE_NAMES = { rm: "RM", reviewer: "Người duyệt" };

export default function WorkspaceAdmin({ identity, onLogout }: {
  identity: WorkspaceIdentity;
  onLogout: () => void;
}) {
  const [accounts, setAccounts] = useState<AssignedAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(0);
  const [filter, setFilter] = useState("");
  const [username, setUsername] = useState("");
  const [caseId, setCaseId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError(null);
    void api.assignments().then((data) => { if (active) setAccounts(data); })
      .catch((failure: unknown) => { if (active) setLoadError(failure); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [refresh]);

  const search = filter.trim().toLowerCase();
  const visible = accounts.filter(({ username, role, cases }) =>
    [username, ROLE_NAMES[role], ...cases].some((item) => item.toLowerCase().includes(search)));
  const selected = accounts.find((account) => account.username === username);
  const selectedCase = caseId.trim().toUpperCase();
  const alreadyAssigned = selected?.cases.includes(selectedCase);
  const assignedCases = new Set(accounts.flatMap(({ cases }) => cases)).size;

  const assign = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected || !selectedCase || alreadyAssigned || busy || loading) return;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      await api.assign(username, selectedCase);
      setAccounts((previous) => previous.map((account) => account.username === username
        ? { ...account, cases: [...new Set([...account.cases, selectedCase])].sort() }
        : account));
      setMessage(`Đã phân công ${selectedCase} cho ${username}.`);
      setCaseId("");
    } catch (failure) { setError(failure); }
    finally { setBusy(false); }
  };

  return <main className="single-workspace workspace-admin">
    <header className="workspace-admin-heading">
      <span className="workspace-logo"><img src="/iuus-logo.png" alt="IuuS" /></span>
      <div><h1>Quản lý phân công</h1><p className="muted">{identity.username} · Quản trị viên</p></div>
      <button type="button" className="btn-secondary" onClick={onLogout}><LogOut size={16} /> Đăng xuất</button>
    </header>
    <div className="workspace-admin-metrics">
      <Metric label="RM" value={loading && !accounts.length ? "—" : accounts.filter((item) => item.role === "rm").length} />
      <Metric label="Người duyệt" value={loading && !accounts.length ? "—" : accounts.filter((item) => item.role === "reviewer").length} />
      <Metric label="Doanh nghiệp đã phân công" value={loading && !accounts.length ? "—" : assignedCases} />
    </div>
    <div className="workspace-admin-grid">
      <section className="card" aria-label="Phân công hồ sơ">
        <div className="card-head"><h2><BriefcaseBusiness size={19} /> Phân công hồ sơ</h2></div>
        <form className="workspace-form stacked" onSubmit={assign}>
          <label><span id="admin-account-label">Tài khoản</span>
            <select aria-labelledby="admin-account-label" value={username}
              onChange={(event) => { setUsername(event.target.value); setMessage(""); }} required disabled={loading || busy}>
              <option value="">Chọn RM hoặc người duyệt</option>
              {accounts.map((account) => <option key={account.username} value={account.username}>{account.username} · {ROLE_NAMES[account.role]}</option>)}
            </select>
          </label>
          <label>Mã doanh nghiệp
            <input list="workspace-demo-cases" value={caseId} onChange={(event) => { setCaseId(event.target.value); setMessage(""); }}
              placeholder="Ví dụ SME0009" autoComplete="off" maxLength={29} required disabled={busy} />
          </label>
          <datalist id="workspace-demo-cases">
            {DEMO_PROFILES.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
          </datalist>
          {alreadyAssigned && <p className="muted small">Tài khoản này đã phụ trách {selectedCase}.</p>}
          {error !== null && <ErrorNotice error={error} />}
          {message && <p className="notice ok" role="status">{message}</p>}
          <button disabled={!selected || !selectedCase || alreadyAssigned || busy || loading}>{busy ? "Đang lưu…" : "Lưu phân công"}</button>
        </form>
        <div className="workspace-admin-roles">
          <p><Users size={16} /><span><strong>RM</strong> phân tích, gửi duyệt và chốt bản tư vấn.</span></p>
          <p><ClipboardCheck size={16} /><span><strong>Người duyệt</strong> kiểm tra, phê duyệt hoặc trả lại bản tư vấn.</span></p>
        </div>
      </section>
      <section className="card" aria-label="Danh sách phân công" aria-busy={loading}>
        <div className="card-head workspace-admin-directory"><h2>Tài khoản và hồ sơ</h2>
          <button type="button" className="btn-secondary btn-sm" onClick={() => setRefresh((value) => value + 1)} disabled={loading || busy}><RotateCw size={15} /> Làm mới</button></div>
        <label className="field">Tìm tài khoản hoặc mã doanh nghiệp
          <input type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Ví dụ SME0009" />
        </label>
        {loadError !== null && <ErrorNotice error={loadError} />}
        {loading && !accounts.length && <Spinner label="Đang tải phân công…" />}
        {!loading && loadError === null && !visible.length && <EmptyState title={search ? "Không tìm thấy kết quả" : "Chưa có tài khoản RM hoặc người duyệt"} />}
        {!!visible.length && <div className="table-wrap"><table className="table">
          <thead><tr><th>Tài khoản</th><th>Vai trò</th><th>Hồ sơ phụ trách</th></tr></thead>
          <tbody>{visible.map((account) => <tr key={account.username}>
            <td><strong>{account.username}</strong></td>
            <td><span className={`badge ${account.role === "rm" ? "ok" : "info"}`}>{ROLE_NAMES[account.role]}</span></td>
            <td>{account.cases.length ? <div className="workspace-admin-case-list">{account.cases.map((id) => <span key={id} className="badge neutral">{id}</span>)}</div>
              : <span className="muted">Chưa phân công</span>}</td>
          </tr>)}</tbody>
        </table></div>}
      </section>
    </div>
    <AdvisoryCachePanel />
  </main>;
}

function AdvisoryCachePanel() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<AdvisoryCacheDashboard>();
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    let pending = false;
    const refresh = async () => {
      if (pending || document.hidden) return;
      pending = true;
      try {
        const next = await api.advisoryCacheMetrics(controller.signal);
        if (!controller.signal.aborted) {
          setData(next);
          setError(null);
        }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure);
      } finally {
        pending = false;
      }
    };
    const onVisibility = () => { void refresh(); };
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, 10_000);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [open]);

  const measured = data?.models.reduce((sum, row) => sum + row.measured_calls, 0) ?? 0;
  const pct = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 1 });
  const count = new Intl.NumberFormat("vi-VN");
  return <details className="card details" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Giám sát cache của AI</summary>
    <p className="muted small">Dữ liệu {data?.window_minutes ?? 60} phút gần nhất. Tự cập nhật mỗi 10 giây khi mở.</p>
    {open && error !== null && <ErrorNotice error={error} />}
    {open && !data && error === null && <Spinner label="Đang tải số liệu cache…" />}
    {open && data && <>
      <p className="muted small">Cập nhật lúc {new Date(data.refreshed_at).toLocaleTimeString("vi-VN")}.
        {data.sample_limited && " Bảng dùng 1.000 lượt có log mới nhất trong khoảng này."}
      </p>
      {!measured && <p className="muted">Chưa có lượt nào mà nhà cung cấp báo đủ số token để tính tỷ lệ.</p>}
      {data.models.length > 0 && <div className="table-wrap"><table className="table">
        <thead><tr><th scope="col">Nhà cung cấp / Model</th><th scope="col">Lượt đo được</th>
          <th scope="col">Lượt dùng cache</th><th scope="col">Token từ cache / đầu vào</th>
          <th scope="col">Tỷ lệ token từ cache</th></tr></thead>
        <tbody>{data.models.map((row) => <tr key={JSON.stringify([row.provider, row.model])}>
          <th scope="row">{row.provider} / {row.model}</th>
          <td>{count.format(row.measured_calls)} / {count.format(row.observed_calls)}</td>
          <td>{row.measured_calls ? count.format(row.hit_calls) : "—"}</td>
          <td>{row.measured_calls ? `${count.format(row.cached_input_tokens)} / ${count.format(row.input_tokens)}` : "—"}</td>
          <td>{row.input_tokens ? pct.format(row.cached_input_tokens / row.input_tokens) : "—"}</td>
        </tr>)}</tbody>
      </table></div>}
    </>}
  </details>;
}
