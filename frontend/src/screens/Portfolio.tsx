import { FormEvent, useEffect, useState } from "react";
import { ArrowRight, Building2, ListFilter, RotateCw } from "lucide-react";
import { api, PortfolioCase, PortfolioData, WorkspaceIdentity } from "../api";
import { EmptyState, ErrorNotice, Metric, Money, Spinner } from "../components/ui";
import { DEMO_PROFILES } from "../workspace";

function priority(row: PortfolioCase) {
  return (row.open_alerts ? 8 : 0) + (row.shortage_within_30_days ? 4 : 0)
    + (row.awaiting_review ? 2 : 0) + (row.missing_documents || row.repayment_warning ? 1 : 0);
}

export default function Portfolio({ identity, onOpen, onLogout }: {
  identity: WorkspaceIdentity; onOpen: (smeId: string) => void; onLogout: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [data, setData] = useState<PortfolioData>();
  const [error, setError] = useState<unknown>(null);
  const [assigned, setAssigned] = useState("");
  const [user, setUser] = useState("");
  const [caseId, setCaseId] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (identity.role === "admin") return;
    let active = true;
    setData(undefined);
    setError(null);
    void api.portfolio(offset, identity.cases).then((result) => { if (active) setData(result); })
      .catch((failure: unknown) => { if (active) setError(failure); });
    return () => { active = false; };
  }, [identity, offset, refresh]);

  const assign = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    setAssigned("");
    try {
      const selected = caseId.trim().toUpperCase();
      await api.assign(user.trim(), selected);
      setAssigned(`Đã phân công ${selected} cho ${user.trim()}.`);
      setCaseId("");
    } catch (failure) { setError(failure); }
    finally { setBusy(false); }
  };

  if (identity.role === "admin") return <section className="screen">
    <header className="screen-header"><div><h2>Phân công hồ sơ</h2><p className="muted">Cấp quyền xử lý hồ sơ cho RM hoặc người duyệt.</p></div>
      <button type="button" className="btn-secondary" onClick={onLogout}>Đăng xuất</button></header>
    <form className="card workspace-form" onSubmit={assign}>
      <label>Tên tài khoản<input value={user} onChange={(event) => setUser(event.target.value)} required /></label>
      <label>Mã doanh nghiệp<input value={caseId} onChange={(event) => setCaseId(event.target.value)} placeholder="SME0009" required /></label>
      <button disabled={busy}>{busy ? "Đang phân công…" : "Phân công"}</button>
    </form>
    {assigned && <p role="status">{assigned}</p>}
    {error !== null && <ErrorNotice error={error} />}
  </section>;

  const rows = [...(data?.cases ?? [])].sort((a, b) => priority(b) - priority(a) || a.sme_id.localeCompare(b.sme_id));
  return <section className="screen">
    <header className="screen-header">
      <div><h2>Danh mục doanh nghiệp</h2><p className="muted">Xem hồ sơ cần ưu tiên và tiếp tục tư vấn.</p></div>
      <button type="button" className="btn-secondary" onClick={() => setRefresh((value) => value + 1)}><RotateCw size={16} /> Làm mới</button>
    </header>
    {error !== null && <ErrorNotice error={error} />}
    {!data && error === null && <Spinner label="Đang tải danh mục…" />}
    {data && <>
      <div className="portfolio-metrics">
        <Metric label="Doanh nghiệp phụ trách" value={data.assigned} />
        <Metric label="Có tuần âm trong 30 ngày" value={data.shortage_within_30_days} />
        <Metric label="Cần đánh giá lại" value={data.needs_reassessment} />
        <Metric label="Đang chờ duyệt" value={data.awaiting_review} />
        <Metric label="Còn thiếu chứng từ" value={data.missing_documents} />
        <Metric label="Cần rà nguồn trả nợ" value={data.repayment_warning} />
      </div>
      <p className="muted small">Các chỉ số tài chính trên trang dùng {data.visible_financial_cases}/{rows.length} hồ sơ có quyền truy cập và có dữ liệu.</p>
      <div className="card">
        <div className="card-head"><h3><ListFilter size={17} /> Hồ sơ cần ưu tiên</h3></div>
        {!rows.length && <EmptyState title="Chưa có hồ sơ được phân công" />}
        {!!rows.length && <div className="table-wrap"><table className="table">
          <thead><tr><th>Doanh nghiệp</th><th>Nhu cầu vốn 26 tuần</th><th>Việc cần xem</th><th>Thao tác</th></tr></thead>
          <tbody>{rows.map((row) => {
            const profile = DEMO_PROFILES.find(({ id }) => id === row.sme_id);
            return <tr key={row.sme_id}>
              <td><strong><Building2 size={14} /> {row.sme_id}</strong>{profile && <div className="small muted">{profile.name}</div>}</td>
              <td><Money value={row.funding_need_vnd} /></td>
              <td>
                {row.unavailable ? "Chưa tải được dữ liệu" : !row.consented ? "Chờ xác nhận quyền" : <>
                  {!!row.open_alerts && <span className="badge warn">{row.open_alerts} cảnh báo</span>}{" "}
                  {row.shortage_within_30_days && <span className="badge danger">Sắp thiếu hụt</span>}{" "}
                  {row.awaiting_review && <span className="badge info">Chờ duyệt</span>}{" "}
                  {row.missing_documents && <span className="badge warn">Thiếu chứng từ</span>}{" "}
                  {row.repayment_warning && <span className="badge warn">Rà nguồn trả nợ</span>}
                  {!priority(row) && <span className="muted">Chưa có việc cần ưu tiên</span>}
                </>}
              </td>
              <td><button type="button" className="btn-secondary btn-sm" onClick={() => onOpen(row.sme_id)} aria-label={`Mở hồ sơ ${row.sme_id}`}>Mở hồ sơ <ArrowRight size={15} /></button></td>
            </tr>;
          })}</tbody>
        </table></div>}
        {(offset > 0 || data.next_offset !== null) && <div className="actions">
          <button type="button" className="btn-secondary" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 8))}>Trang trước</button>
          <button type="button" className="btn-secondary" disabled={data.next_offset === null} onClick={() => setOffset(data.next_offset ?? offset)}>Trang sau</button>
        </div>}
      </div>
    </>}
  </section>;
}
