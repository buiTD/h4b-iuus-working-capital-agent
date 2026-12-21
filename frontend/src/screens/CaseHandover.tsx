import { useEffect, useState } from "react";
import { api, HandoverData, HandoverMode, ProductivityData } from "../api";
import { EmptyState, ErrorNotice, Metric, Spinner, useRequestGuard } from "../components/ui";

const MODES: Record<HandoverMode, string> = {
  summary: "Tóm tắt hồ sơ", changes: "Xem thay đổi", pending: "Việc cần làm", handover: "Tạo ghi chú bàn giao",
};
const SOURCES = { analysis: "Dự báo & hồ sơ", alerts: "Cảnh báo", history: "Lịch sử tư vấn" } as const;

export default function CaseHandover({ smeId, onSource }: {
  smeId: string; onSource: (source: keyof typeof SOURCES, reference: string) => void;
}) {
  const [result, setResult] = useState<HandoverData>();
  const [busy, setBusy] = useState<HandoverMode | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [metricsError, setMetricsError] = useState<unknown>(null);
  const [metrics, setMetrics] = useState<ProductivityData>();
  const guard = useRequestGuard();
  useEffect(() => {
    let mounted = true;
    void api.productivity(smeId).then((data) => { if (mounted) setMetrics(data); })
      .catch((failure: unknown) => { if (mounted) setMetricsError(failure); });
    return () => { mounted = false; guard.cancel(); };
  }, [smeId, guard.cancel]);
  const generate = async (mode: HandoverMode) => {
    if (busy) return;
    const ticket = guard.next();
    setBusy(mode); setError(null); setResult(undefined);
    try {
      const handover = await api.handover(smeId, mode);
      if (guard.isCurrent(ticket)) setResult(handover);
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setBusy(null); }
  };
  return <section className="screen">
    <header className="screen-header"><div><h2>Bàn giao hồ sơ</h2><p className="muted">Theo dõi việc còn lại và mở nguồn đối chiếu cho từng thông tin.</p></div></header>
    <div className="card">
      <div className="actions">{Object.entries(MODES).map(([mode, label]) => <button
        type="button" className="btn-secondary" key={mode} disabled={busy !== null}
        onClick={() => void generate(mode as HandoverMode)}>{busy === mode ? "Đang tổng hợp…" : label}</button>)}</div>
      {error !== null && <ErrorNotice error={error} />}
      {!!busy && <Spinner label="Đang đọc dữ kiện đã lưu…" />}
      {result && <div aria-live="polite">
        <h3>{MODES[result.mode]}</h3>
        <p className="small muted">{result.llm_used ? "AI đã sắp xếp các dữ kiện có nguồn." : "Dữ kiện được tổng hợp theo quy tắc."}</p>
        {result.facts.length ? <ul className="item-list compact">{result.facts.map((fact, index) =>
          <li key={index}><p>{fact.text}</p>
            <button type="button" className="btn-secondary btn-sm" onClick={() => onSource(fact.source, fact.reference)}>{SOURCES[fact.source]} <span className="small">· {fact.reference}</span></button>
          </li>)}</ul> : <EmptyState title="Chưa có dữ kiện cho mục này" />}
      </div>}
    </div>
    <div className="card">
      <h3>Số liệu vận hành hồ sơ</h3>
      <p className="muted small">Thời gian từ lúc tạo phiên đến lần đầu chốt bản tư vấn bao gồm cả thời gian chờ duyệt.</p>
      {metricsError !== null && <ErrorNotice error={metricsError} />}
      {!metrics && metricsError === null && <Spinner label="Đang tổng hợp số liệu…" />}
      {metrics && <div className="portfolio-metrics">
        <Metric label="Đã tạo phiên" value={metrics.started_sessions} />
        <Metric label="Đã chốt tư vấn" value={metrics.published_sessions} />
        <Metric label="Trung vị đến lúc chốt" value={metrics.median_elapsed_minutes === null ? "Chưa có mẫu" : `${metrics.median_elapsed_minutes.toLocaleString("vi-VN")} phút`} />
        <Metric label="Phiên bản đã lưu" value={metrics.revisions} />
        <Metric label="Lượt gọi AI ghi nhận" value={metrics.provider_calls_in_sample} hint={`Trong ${metrics.ai_traces_in_sample} log gần nhất, tối đa ${metrics.sample_limit}.`} />
      </div>}
    </div>
  </section>;
}
