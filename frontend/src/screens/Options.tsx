import { useEffect, useState } from "react";
import { api, fmtDate, fmtPct, Analysis, ChecklistItem, CreditFile, NonCreditPlan, OptimizeResponse, ProductOption } from "../api";
import DecisionBanner from "../components/DecisionBanner";
import Drawer from "../components/Drawer";
import { OptionEvidence } from "../components/FinancialEvidence";
import { COVERAGE_BAND, DECISION, labelOf } from "../labels";
import {
  EmptyState,
  ErrorNotice,
  LabelBadge,
  Metric,
  Money,
  Notice,
  ScreenHeader,
  Spinner,
  useRequestGuard,
} from "../components/ui";

interface Props {
  smeId: string;
  consented: boolean;
  onGoConsent: () => void;
  onResult: (result: Analysis) => void;
  nonCreditContext: OptimizeResponse | null;
  fundingPlan: NonCreditPlan | null;
  onFundingPlan: (plan: NonCreditPlan | null) => void;
  onClearNonCredit: () => void;
}

function pct(rate: number | null | undefined): string {
  return rate ? `${fmtPct(rate, 2)}/năm` : "—";
}

/** Feasibility label that never calls an option "feasible" when the case advises no loan
 * or when the option has no repayment source attached. */
function feasibility(option: ProductOption, noBorrow: boolean): string {
  if (noBorrow) return "Không đề xuất (tham chiếu)";
  if (option.repayment_sources.length === 0) return "Chưa gắn nguồn trả";
  return option.ready ? "Đạt kiểm tra" : "Có điều kiện";
}

function ChecklistGroup({ title, items, bankRetrieved = false }: { title: string; items: ChecklistItem[]; bankRetrieved?: boolean }) {
  if (items.length === 0) return null;
  return (
    <div>
      <h4>{title}</h4>
      <ul className="doc-list">
        {items.map((c) => {
          // A bank-retrieved item marked missing is not something the SME must supply:
          // the bank pulls it under the recorded consent, so show it as pending retrieval.
          const state = c.source === "unknown" ? "unknown" : c.missing ? (bankRetrieved ? "pending" : "missing") : "ok";
          return (
            <li key={c.ma_ho_so} className={state === "pending" ? "unknown" : state}>
              <span className="doc-icon" aria-hidden="true">
                {state === "ok" ? "✓" : state === "missing" ? "✕" : state === "pending" ? "↻" : "?"}
              </span>
              <span>{c.ten_ho_so}</span>
              <span className="doc-state">
                {state === "ok" ? "Đủ" : state === "missing" ? "Thiếu" : state === "pending" ? "Chờ ngân hàng truy xuất" : "Chưa rõ"}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function Options({ smeId, consented, onGoConsent, onResult, nonCreditContext, fundingPlan, onFundingPlan, onClearNonCredit }: Props) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [creditFile, setCreditFile] = useState<CreditFile | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [evidence, setEvidence] = useState<ProductOption | null>(null);
  const guard = useRequestGuard();

  const run = async () => {
    const ticket = guard.next();
    setLoading(true);
    setError(null);
    setCreditFile(null);
    try {
      const result = await api.analyze(smeId, fundingPlan);
      if (!guard.isCurrent(ticket)) return;
      setAnalysis(result);
      onResult(result);
      const product = result.top_option?.ma_san_pham;
      if (product) {
        try {
          const file = await api.creditFile(smeId, product);
          if (guard.isCurrent(ticket)) setCreditFile(file);
        } catch (e) {
          // Keep the analysis visible; only the product checklist is unavailable.
          if (guard.isCurrent(ticket)) setError(e);
        }
      }
    } catch (e) {
      if (guard.isCurrent(ticket)) {
        setError(e);
        setAnalysis(null);
      }
    } finally {
      if (guard.isCurrent(ticket)) setLoading(false);
    }
  };

  useEffect(() => {
    guard.cancel();
    setAnalysis(null);
    setCreditFile(null);
    setError(null);
    setLoading(false);
    if (consented) void run();
  }, [smeId, consented, fundingPlan]);

  const top = analysis?.top_option ?? null;
  const needDelta = nonCreditContext
    ? nonCreditContext.funding_need_after_26w_vnd - nonCreditContext.funding_need_before_26w_vnd
    : 0;
  const alt = analysis?.vpbank_alternative ?? null;
  const improvement = alt?.improvement_conditions;
  const screening = analysis?.screening_counts;
  const checklist = analysis?.checklist ?? [];
  const peer = alt ?? analysis?.ranked_options.find((option) => option.ma_san_pham !== top?.ma_san_pham);
  const noBorrow = analysis?.decision === "do_not_borrow_structural" || analysis?.decision === "defer_and_restructure"
    || analysis?.decision === "no_feasible_credit" || analysis?.decision === "no_action" || analysis?.decision === "monitor_buffer"
    || analysis?.decision === "insufficient_evidence";
  const pendingPlan = nonCreditContext?.non_credit;
  const samePlan = pendingPlan && JSON.stringify(pendingPlan) === JSON.stringify(fundingPlan);

  return (
    <section className="screen">
      <ScreenHeader
        step={4}
        title="So sánh phương án & ghép sản phẩm"
        description="So sánh số tiền tài trợ, thời điểm giải ngân, chi phí và khả năng trả nợ của từng phương án."
        actions={
          <button type="button" onClick={() => void run()} disabled={loading}>
            {loading ? <Spinner label="Đang đánh giá..." /> : analysis ? "Đánh giá lại" : "Đánh giá sản phẩm"}
          </button>
        }
      />
      {fundingPlan && (
        <Notice tone="info" title="Đang xét theo phương án phi tín dụng đã chọn">
          Nhu cầu vốn, bảng xếp hạng và stress-test dùng cùng giả định.
          <button type="button" className="btn-secondary btn-sm" disabled={loading} onClick={() => onFundingPlan(null)}>
            Dùng lại dự báo cơ sở
          </button>
        </Notice>
      )}
      {error !== null && <ErrorNotice error={error} onGoConsent={onGoConsent} />}
      {!analysis && !loading && error === null && (
        <EmptyState title="Chưa có đánh giá">
          Nhấn <strong>Đánh giá sản phẩm</strong> để so sánh phương án cho {smeId}.
        </EmptyState>
      )}
      {loading && !analysis && <div className="skeleton" />}
      {analysis && (
        <>
          <div className="summary-bar">
            <div>
              <span className="muted small">Khuyến nghị của hệ thống</span>
              <div className="summary-value">
                <LabelBadge def={labelOf(DECISION, analysis.decision)} code={analysis.decision} />
              </div>
            </div>
            <div>
              <span className="muted small">Phạm vi tư vấn</span>
              <div className="summary-value">
                {analysis.pham_vi_tu_van === "chi_vpbank"
                  ? "Chỉ sản phẩm VPBank"
                  : analysis.pham_vi_tu_van === "thi_truong"
                    ? "Toàn thị trường"
                    : analysis.pham_vi_tu_van}
              </div>
            </div>
            <div>
              <span className="muted small">Nhu cầu vốn cơ sở (26 tuần)</span>
              <div className="summary-value">
                <Money value={analysis.forecast.funding_need_26w_vnd} />
              </div>
            </div>
          </div>

          {analysis.decision_branch && <DecisionBanner branch={analysis.decision_branch} />}
          {nonCreditContext && (
            <div className="card">
              <div className="card-head">
                <h3>Nhu cầu vốn trước và sau mô phỏng</h3>
                <button type="button" className="btn-secondary btn-sm" onClick={onClearNonCredit}>Bỏ đối chiếu</button>
              </div>
              <div className="forecast-funding">
                <div><span>Nhu cầu cơ sở</span><strong><Money value={nonCreditContext.funding_need_before_26w_vnd} /></strong></div>
                <div><span>Nhu cầu sau mô phỏng</span><strong><Money value={nonCreditContext.funding_need_after_26w_vnd} /></strong></div>
                <div>
                  <span>{needDelta < 0 ? "Nhu cầu giảm" : needDelta > 0 ? "Nhu cầu tăng" : "Nhu cầu không đổi"}</span>
                  {needDelta !== 0 && <strong><Money value={Math.abs(needDelta)} /></strong>}
                </div>
              </div>
              <p className="muted small">{samePlan
                ? "Các phương án vay bên dưới đã được tính lại theo kết quả mô phỏng này."
                : "Chỉ áp dụng khi đã xác nhận các khoản thu, chi hoặc vốn bổ sung có thể thực hiện."}</p>
              {pendingPlan && !samePlan && <button type="button" disabled={loading} onClick={() => onFundingPlan(pendingPlan)}>
                Áp dụng và tính lại phương án vay
              </button>}
            </div>
          )}
          {analysis.structural_gate?.rm_review_required && (
            <Notice tone="danger" title="Bằng chứng lỗ cơ cấu mâu thuẫn (biên gộp và EBITDA), cần RM xem xét">
              {analysis.structural_gate.note}
            </Notice>
          )}
          {analysis.decision === "do_not_borrow_structural" && analysis.structural_gate && (
            <details className="details card"><summary>Xem bằng chứng lỗ cơ cấu</summary>
              <p>{analysis.structural_gate.note}</p>
              <dl className="drawer-facts">
                <div><dt>EBITDA âm</dt><dd>{analysis.structural_gate.ebitda_negative_months} tháng được kiểm tra trong dữ liệu BTC</dd></div>
                <div><dt>Chênh lệch biên gộp và tỷ lệ chi phí vận hành</dt><dd>{analysis.gross_margin_delta_pct.toLocaleString("vi-VN", { maximumFractionDigits: 2 })} điểm phần trăm</dd></div>
                <div><dt>Thiếu hụt vận hành hàng tháng</dt><dd><Money value={analysis.monthly_operating_shortfall_vnd} /></dd></div>
              </dl>
            </details>
          )}

          {top && peer && (
            <div className="card comparison-card">
              <div className="card-head"><h3>So sánh trực tiếp</h3><span className="muted small">{noBorrow ? "Chỉ để tham chiếu, hồ sơ không đề xuất vay" : "Kết quả sàng lọc"}</span></div>
              <div className="table-wrap"><table className="table option-comparison">
                <thead><tr><th>Tiêu chí</th><th>{top.ma_san_pham}<small>{top.nha_cung_cap}</small></th><th>{peer.ma_san_pham}<small>{peer.nha_cung_cap}</small></th></tr></thead>
                <tbody>
                  <tr><th>Số tiền tài trợ</th><td><Money value={top.amount_vnd} /></td><td><Money value={peer.amount_vnd} /></td></tr>
                  <tr><th>Phần nhu cầu được đáp ứng</th><td>{fmtPct(top.coverage_ratio)}</td><td>{fmtPct(peer.coverage_ratio)}</td></tr>
                  <tr><th>Thời gian dùng vốn</th><td>{top.days_used ? top.days_used + " ngày" : "—"}</td><td>{peer.days_used ? peer.days_used + " ngày" : "—"}</td></tr>
                  <tr><th>Chi phí ước tính</th><td><Money value={top.estimated_cost_vnd} /></td><td><Money value={peer.estimated_cost_vnd} /></td></tr>
                  <tr><th>Chênh lệch chi phí</th><td>Mốc so sánh</td><td>{peer.estimated_cost_vnd !== null && top.estimated_cost_vnd !== null ? <Money value={peer.estimated_cost_vnd - top.estimated_cost_vnd} /> : "—"}</td></tr>
                  <tr><th>Nguồn trả</th><td>{top.repayment_sources.length ? `${top.repayment_sources.length} nguồn` : "Chưa có"}</td><td>{peer.repayment_sources.length ? `${peer.repayment_sources.length} nguồn` : "Chưa có"}</td></tr>
                  <tr><th>Giải ngân kịp nhu cầu</th><td>{top.timely ? "Có" : "Chưa đạt"}</td><td>{peer.timely ? "Có" : "Chưa đạt"}</td></tr>
                  <tr><th>Khả thi</th><td>{feasibility(top, noBorrow)}</td><td>{feasibility(peer, noBorrow)}</td></tr>
                </tbody>
              </table></div>
            </div>
          )}
          {noBorrow && <Notice tone="warn" title="Phương án sàng lọc chỉ để RM đối chiếu">
            Kết luận của hồ sơ chưa đề xuất khoản vay.
          </Notice>}
          {top ? (
            <div className="card card-primary">
              <div className="card-head">
                <div>
                  <span className="eyebrow">{noBorrow ? "Phương án tham chiếu" : "Phương án dẫn đầu"}</span>
                  <h3>
                    {top.ten_san_pham} <span className="muted">({top.ma_san_pham})</span>
                  </h3>
                  <span className="muted small">{top.nha_cung_cap}</span>
                </div>
                <div className={`score${noBorrow ? " muted" : ""}`} title={noBorrow ? "Điểm sàng lọc sản phẩm, không phải đề xuất vay" : "Điểm tham khảo 0–100"}>
                  <strong>{top.score}</strong>
                  <span>/100</span>
                </div>
              </div>
              <div className="metrics">
                <Metric label="Số tiền định cỡ" value={<Money value={top.amount_vnd} />} tone={!noBorrow && top.ready ? "ok" : "neutral"} />
                <Metric label="Chi phí ước tính" value={<Money value={top.estimated_cost_vnd} />} />
                <Metric label="Lãi suất" value={pct(top.annual_rate)} />
                <Metric
                  label="Thời gian dùng vốn"
                  value={top.days_used ? `${top.days_used} ngày` : "—"}
                  hint={`Kỳ hạn tối đa ${top.tenor_days} ngày`}
                />
              </div>
              <dl className="kv">
                <dt>Giải ngân sớm nhất</dt>
                <dd>{fmtDate(top.earliest_disbursement_date)}</dd>
                <dt>Trả hết dự kiến</dt>
                <dd>{top.payoff_date ? fmtDate(top.payoff_date) : "Chưa xác định"}</dd>
                <dt>Trạng thái</dt>
                <dd>
                  {noBorrow || top.repayment_sources.length === 0
                    ? <span className="badge warn">{feasibility(top, noBorrow)}</span>
                    : top.ready ? <span className="badge ok">Sẵn sàng</span> : <span className="badge warn">Có điều kiện</span>}
                </dd>
              </dl>
              <h4>Nguồn trả nợ</h4>
              {top.repayment_sources.length > 0 ? (
                <ul className="item-list compact">
                  {top.repayment_sources.map((s) => (
                    <li key={s.record_id}>
                      <span className="mono-text">{s.record_id}</span>
                      <span className="muted small">{fmtDate(s.expected_date)}</span>
                      <span className="item-amount">
                        <Money value={s.amount_vnd} />
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">Chưa gắn được nguồn trả nợ.</p>
              )}
              {top.risk_note && (
                <Notice tone="warn" title="Ghi chú rủi ro">
                  {top.risk_note}
                </Notice>
              )}
            </div>
          ) : (
            <Notice tone="info" title="Không có phương án vay dẫn đầu">
              Không có sản phẩm nào đáp ứng đủ điều kiện để đề xuất cho hồ sơ này.
            </Notice>
          )}

          {alt && (
            <div className="card card-accent">
              <div className="card-head">
                <div>
                  <span className="eyebrow">Phương án VPBank gần nhất</span>
                  <h3>
                    {alt.ten_san_pham} <span className="muted">({alt.ma_san_pham})</span>
                  </h3>
                </div>
                <div className="score">
                  <strong>{alt.score}</strong>
                  <span>/100</span>
                </div>
              </div>
              <p>
                Số tiền <strong><Money value={alt.amount_vnd} /></strong> · Chi phí ước tính{" "}
                <Money value={alt.estimated_cost_vnd} /> · Lãi suất {pct(alt.annual_rate)}
              </p>
              {alt.reason_gap && <p className="muted">{alt.reason_gap}</p>}
              {improvement && (
                <div className="comparison-conditions">
                  <h4>Khi nào nên ưu tiên VPBank?</h4>
                  <ul className="bullet-list">
                    {improvement.cost_reduction_to_rank_first_vnd !== null && (
                      <li>Nếu tổng chi phí giảm ít nhất <strong><Money value={improvement.cost_reduction_to_rank_first_vnd} /></strong>, còn tối đa <Money value={improvement.target_cost_vnd} />. Giả định lịch giải ngân, số tiền và khả năng trả nợ giữ nguyên.</li>
                    )}
                    {improvement.deadline_from && improvement.deadline_through && (
                      <li>Nếu cần vốn {improvement.deadline_from === improvement.deadline_through
                        ? <>ngày <strong>{fmtDate(improvement.deadline_from)}</strong></>
                        : <>từ <strong>{fmtDate(improvement.deadline_from)}</strong> đến <strong>{fmtDate(improvement.deadline_through)}</strong></>}, VPBank có thể kịp giải ngân sớm hơn. Kiểm tra lại dòng tiền theo hạn chi mới.</li>
                    )}
                    {improvement.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}
                    {!improvement.blockers.length && improvement.cost_reduction_to_rank_first_vnd === null && !improvement.deadline_from && (
                      <li>Chưa có điều kiện về chi phí hoặc thời hạn đủ để đưa phương án này lên trước.</li>
                    )}
                  </ul>
                </div>
              )}
            </div>
          )}

          <div className="card card-accent plan-b">
            <div className="card-head"><h3>Plan B và rút vốn đúng quy mô</h3></div>
            <p className="rm-hint">Khi tư vấn vay ít hơn hoặc ngắn hơn, nên đề xuất kèm <strong>hạn mức dự phòng</strong> có thể giải ngân bổ sung trong 24–48 giờ, và chỉ <strong>rút đúng phần cần</strong> (ví dụ duyệt 1,5 tỷ, rút trước 1 tỷ trong 3 tháng). Đây là gợi ý tư vấn, hạn mức và thời gian giải ngân thực tế phụ thuộc quy định sản phẩm và kết quả thẩm định.</p>
          </div>

          <div className="card">
            <div className="card-head">
              <h3>{noBorrow ? "Bảng xếp hạng tham chiếu" : "Bảng xếp hạng phương án"}</h3>
              <span className="muted small">
                {analysis.ranked_options.length} phương án được xếp hạng{noBorrow ? " · hồ sơ không đề xuất vay" : ""}
              </span>
            </div>
            {screening && <p className="muted small">
              {screening.products_in_scope} trong phạm vi · {screening.appendix_a_passed} qua Appendix A · {screening.sizing_passed ?? "Chưa chạy"} qua kiểm tra số tiền và kỳ hạn · {screening.repayment_ready} đủ điều kiện dòng tiền và trả nợ
            </p>}
            <p className="muted small">Điểm chỉ để tham khảo. Thứ tự ưu tiên khả năng trả nợ, kịp hạn chi, phần thiếu vốn còn lại, chi phí, ngày có thể giải ngân và mã sản phẩm.</p>
            {analysis.ranked_options.length === 0 ? (
              <p className="muted">Không có sản phẩm nào đạt điều kiện.</p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Sản phẩm</th>
                      <th>Nhà cung cấp</th>
                      <th className="num">Số tiền</th>
                      <th className="num">Chi phí</th>
                      <th>Mức đáp ứng</th>
                      <th className="num">Điểm tham khảo</th>
                      <th>Sẵn sàng</th>
                    </tr>
                  </thead>
                  <tbody>
                    {analysis.ranked_options.map((o, i) => (
                      <tr key={o.ma_san_pham} className={i === 0 ? "row-top" : ""}>
                        <td>{i + 1}</td>
                        <td>
                          <strong>{o.ma_san_pham}</strong>
                          <div className="muted small">{o.ten_san_pham}</div>
                          {(o.pricing_evidence || o.score_evidence) && <button type="button" className="btn-secondary btn-sm evidence-trigger" onClick={() => setEvidence(o)} aria-label={`Xem cách tính ${o.ma_san_pham}`}>Xem cách tính</button>}
                        </td>
                        <td>{o.nha_cung_cap}</td>
                        <td className="num">
                          <Money value={o.amount_vnd} />
                        </td>
                        <td className="num">
                          <Money value={o.estimated_cost_vnd} />
                        </td>
                        <td>
                          <div className="tag-row">
                            <LabelBadge def={labelOf(COVERAGE_BAND, o.coverage_band)} code={o.coverage_band} />
                            {o.beyond_catalogue_tenor && <span className="badge warn">Vượt kỳ hạn</span>}
                            {o.buffer_breach_after_payoff && (
                              <span className={`badge ${o.buffer_recovers_by_week26 ? "info" : "danger"}`}>
                                {o.buffer_recovers_by_week26 ? "Dưới vùng đệm (có phục hồi)" : "Dưới vùng đệm"}
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="num strong">{o.score}</td>
                        <td>{o.ready ? <span className="badge ok">✓ Có</span> : <span className="muted">—</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {analysis.ineligible_options.length > 0 && (
            <details className="details card">
              <summary>Sản phẩm bị loại ({analysis.ineligible_options.length})</summary>
              <ul className="item-list compact">
                {analysis.ineligible_options.map((o) => (
                  <li key={o.ma_san_pham}>
                    <strong>{o.ma_san_pham}</strong>
                    {o.first_rule_id && <span className="code-tag info">{o.first_rule_id}</span>}
                    <span className="muted small">{o.first_reason}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}

          {(checklist.length > 0 || creditFile) && (
            <div className="grid-2">
              {checklist.length > 0 && (
                <div className="card">
                  <h3>Checklist hồ sơ chung</h3>
                  <ChecklistGroup
                    title="Ngân hàng tự truy xuất (đã có consent)"
                    items={checklist.filter((c) => c.source === "bank_retrieved")}
                    bankRetrieved
                  />
                  <ChecklistGroup
                    title="Khách hàng cần cung cấp"
                    items={checklist.filter((c) => c.source === "customer_supplied")}
                  />
                  <ChecklistGroup
                    title="Chưa rõ tình trạng"
                    items={checklist.filter((c) => c.source === "unknown")}
                  />
                </div>
              )}
              {creditFile && (
                <div className="card">
                  <h3>Hồ sơ cho {creditFile.ten_san_pham}</h3>
                  {creditFile.missing_documents.length === 0 ? (
                    <Notice tone="ok" title="Hồ sơ đã đầy đủ theo danh mục hiện có" />
                  ) : (
                    <ul className="doc-list">
                      {creditFile.missing_documents.map((d) => (
                        <li key={d} className="missing">
                          <span className="doc-icon" aria-hidden="true">✕</span>
                          <span>{d}</span>
                          <span className="doc-state">Thiếu</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {creditFile.available_documents.length > 0 && (
                    <ul className="doc-list">
                      {creditFile.available_documents.map((d) => (
                        <li key={d} className="ok">
                          <span className="doc-icon" aria-hidden="true">✓</span>
                          <span>{d}</span>
                          <span className="doc-state">Đủ</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}
      {evidence && <Drawer title="Cách tính phương án" onClose={() => setEvidence(null)}><OptionEvidence option={evidence} /></Drawer>}
    </section>
  );
}
