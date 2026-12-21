import { useEffect, useState } from "react";
import { api, fmtDate, NonCreditPlan, SavedScenario, StressResult } from "../api";
import { LabelBadge, ErrorNotice, Money, Spinner, useRequestGuard } from "../components/ui";
import { repaymentVerdict } from "../labels";

export default function ScenarioComparison({ smeId, result, fundingPlan, canDraft, onReview }: {
  smeId: string; result: StressResult | null; fundingPlan: NonCreditPlan | null; canDraft: boolean;
  onReview: (saved: SavedScenario) => void;
}) {
  const [saved, setSaved] = useState<SavedScenario[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const guard = useRequestGuard();
  useEffect(() => {
    let active = true;
    void api.savedScenarios(smeId).then((items) => { if (active) setSaved((current) => current.length ? current : items); })
      .catch((failure: unknown) => { if (active) setError(failure); });
    return () => { active = false; guard.cancel(); };
  }, [smeId, guard.cancel]);
  const save = async () => {
    if (!result || loading) return;
    const ticket = guard.next();
    setLoading(true); setError(null);
    try {
      const item = await api.saveScenario(smeId, {
        invoice_id: result.scenario.invoice_id, delay_days: result.scenario.delay_days, non_credit: fundingPlan,
      });
      if (guard.isCurrent(ticket)) {
        setSaved((items) => [item, ...items].slice(0, 16));
        setSelected((keys) => [...keys.slice(-2), item.scenario_id]);
      }
    } catch (failure) { if (guard.isCurrent(ticket)) setError(failure); }
    finally { if (guard.isCurrent(ticket)) setLoading(false); }
  };
  const compare = saved.filter(({ scenario_id }) => selected.includes(scenario_id));
  return <details className="details card" open={selected.length > 0 || undefined}>
    <summary>Kịch bản đã lưu & so sánh</summary>
    <p className="muted small">Chọn tối đa ba kịch bản. Mỗi bản giữ nguyên hóa đơn, số ngày chậm và biện pháp phi tín dụng lúc lưu.</p>
    {result && canDraft && <button type="button" className="btn-secondary" disabled={loading} onClick={() => void save()}>{loading ? <Spinner label="Đang lưu…" /> : `Lưu kịch bản +${result.scenario.delay_days} ngày`}</button>}
    {error !== null && <ErrorNotice error={error} />}
    {!saved.length && <p className="muted">Hồ sơ chưa có kịch bản đã lưu.</p>}
    <ul className="item-list compact">{saved.map((item) => {
      const checked = selected.includes(item.scenario_id);
      return <li key={item.scenario_id}><label className="inline-check">
        <input type="checkbox" checked={checked} disabled={!checked && selected.length >= 3}
          onChange={(event) => setSelected((keys) => event.target.checked ? [...keys, item.scenario_id] : keys.filter((key) => key !== item.scenario_id))} />
        {item.inputs.invoice_id} · +{item.inputs.delay_days} ngày · {fmtDate(item.created_at)}
      </label></li>;
    })}</ul>
    {!!compare.length && <div className="table-wrap"><table className="table">
      <thead><tr><th>Chỉ tiêu</th>{compare.map((item) => <th key={item.scenario_id}>+{item.inputs.delay_days} ngày <small>· {item.inputs.invoice_id}</small></th>)}</tr></thead>
      <tbody>
        <tr><th scope="row">Ngày thu sau mô phỏng</th>{compare.map((item) => <td key={item.scenario_id}>{fmtDate(item.result.scenario.revised_date)}</td>)}</tr>
        <tr><th scope="row">Nhu cầu vốn 26 tuần</th>{compare.map((item) => <td key={item.scenario_id}><Money value={item.result.comparison?.baseline_funding_need_26w_vnd} /> → <Money value={item.result.stressed_analysis.forecast.funding_need_26w_vnd} /></td>)}</tr>
        <tr><th scope="row">Phương án sau mô phỏng</th>{compare.map((item) => <td key={item.scenario_id}>{item.result.stressed_top?.ma_san_pham ?? "—"}</td>)}</tr>
        <tr><th scope="row">Chi phí sau mô phỏng</th>{compare.map((item) => <td key={item.scenario_id}><Money value={item.result.stressed_top?.estimated_cost_vnd} /></td>)}</tr>
        <tr><th scope="row">Nguồn trả</th>{compare.map((item) => <td key={item.scenario_id}><LabelBadge def={repaymentVerdict(item.result)} /></td>)}</tr>
        <tr><th scope="row">Biện pháp phi tín dụng</th>{compare.map((item) => <td key={item.scenario_id}>{item.inputs.non_credit?.levers.length ?? 0} biện pháp</td>)}</tr>
        {canDraft && <tr><th scope="row">Chọn để duyệt</th>{compare.map((item) => <td key={item.scenario_id}>
          {item.result.mapping_status !== "horizon_exceeded" && <button className="btn-secondary btn-sm" type="button" onClick={() => onReview(item)}>Dùng kịch bản này</button>}
        </td>)}</tr>}
      </tbody>
    </table></div>}
  </details>;
}
