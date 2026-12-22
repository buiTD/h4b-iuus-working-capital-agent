import { useEffect, useState } from "react";
import { ArrowRight, Building2, ListFilter, RotateCw } from "lucide-react";
import { api, PortfolioCase, PortfolioData, WorkspaceIdentity } from "../api";
import { EmptyState, ErrorNotice, Metric, Money, Spinner } from "../components/ui";
import { DEMO_PROFILES } from "../workspace";

function priority(row: PortfolioCase) {
  return (row.open_alerts ? 8 : 0) + (row.shortage_within_30_days ? 4 : 0)
    + (row.awaiting_review ? 2 : 0) + (row.missing_documents || row.repayment_warning ? 1 : 0);
}

export default function Portfolio({ identity, onOpen, onOpenQueue }: {
  identity: WorkspaceIdentity;
  onOpen: (smeId: string) => void;
  onOpenQueue?: (smeId: string) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [data, setData] = useState<PortfolioData>();
  const [error, setError] = useState<unknown>(null);
  const reviewer = identity.role === "reviewer";

  useEffect(() => {
    const controller = new AbortController();
    setData(undefined);
    setError(null);
    void api.portfolio(offset, identity.cases, controller.signal).then((result) => {
      if (!controller.signal.aborted) setData(result);
    }).catch((failure: unknown) => { if (!controller.signal.aborted) setError(failure); });
    return () => controller.abort();
  }, [identity, offset, refresh]);

  const rows = [...(data?.cases ?? [])].sort((a, b) =>
    (reviewer ? Number(Boolean(b.awaiting_review)) - Number(Boolean(a.awaiting_review)) : 0)
    || priority(b) - priority(a) || a.sme_id.localeCompare(b.sme_id));
  const loading = !data && error === null;
  return <section className="screen">
    <header className="screen-header">
      <div><h2>{reviewer ? "Danh mục duyệt hồ sơ" : "Danh mục doanh nghiệp"}</h2>
        <p className="muted">{reviewer ? "Xem hồ sơ RM đã gửi để kiểm tra, phê duyệt hoặc trả lại." : "Xem hồ sơ cần ưu tiên, tiếp tục phân tích và gửi tư vấn để duyệt."}</p></div>
      <button type="button" className="btn-secondary" disabled={loading} onClick={() => setRefresh((value) => value + 1)}><RotateCw size={16} /> Làm mới</button>
    </header>
    {error !== null && <ErrorNotice error={error} />}
    {loading && <div className="card workspace-load-panel" aria-busy="true">
      <Spinner label="Đang tải danh mục…" />
      <div className="workspace-loading-rows" aria-hidden="true"><span /><span /><span /></div>
    </div>}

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
        <div className="card-head"><h3><ListFilter size={17} /> {reviewer ? "Hồ sơ được phân công" : "Hồ sơ cần ưu tiên"}</h3></div>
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
              <td>{reviewer && row.awaiting_review && onOpenQueue
                ? <button type="button" className="btn-sm" onClick={() => onOpenQueue(row.sme_id)} aria-label={`Xem phiên chờ duyệt ${row.sme_id}`}>Xem phiên chờ duyệt <ArrowRight size={15} /></button>
                : <button type="button" className="btn-secondary btn-sm" onClick={() => onOpen(row.sme_id)} aria-label={`Mở hồ sơ ${row.sme_id}`}>Mở hồ sơ <ArrowRight size={15} /></button>}</td>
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
