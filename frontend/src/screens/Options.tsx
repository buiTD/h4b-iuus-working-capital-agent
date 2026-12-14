import { useState } from "react";
import { api, fmtVnd, Analysis, CreditFile } from "../api";

export default function Options({ smeId }: { smeId: string }) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [creditFile, setCreditFile] = useState<CreditFile | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const run = async () => {
    setLoading(true);
    setError("");
    setCreditFile(null);
    try {
      const result = await api.analyze(smeId);
      setAnalysis(result);
      const product = result.top_option?.ma_san_pham;
      if (product) setCreditFile(await api.creditFile(smeId, product));
    } catch (e) {
      setError(String(e));
      setAnalysis(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <h2>So sánh phương án & Ghép sản phẩm</h2>
      <button onClick={run} disabled={loading}>
        {loading ? "Đang đánh giá..." : `Đánh giá sản phẩm cho ${smeId}`}
      </button>
      {error && <p className="error">{error}</p>}
      {analysis && (
        <>
          <p>
            Quyết định đề xuất: <span className="badge info">{analysis.decision}</span> — Phạm vi:{" "}
            {analysis.pham_vi_tu_van}
          </p>
          {analysis.top_option && (
            <div className="card highlight">
              <h3>
                Phương án dẫn đầu: {analysis.top_option.ten_san_pham} (
                {analysis.top_option.ma_san_pham})
              </h3>
              <p>
                Số tiền: <strong>{fmtVnd(analysis.top_option.amount_vnd)}</strong> — Chi phí ước
                tính: {fmtVnd(analysis.top_option.estimated_cost_vnd)} — Lãi suất:{" "}
                {analysis.top_option.annual_rate
                  ? `${(analysis.top_option.annual_rate * 100).toFixed(2)}%/năm`
                  : "—"}{" "}
                — Điểm: {analysis.top_option.score}/100
              </p>
              <p>
                Giải ngân sớm nhất: {analysis.top_option.earliest_disbursement_date} — Ngày trả
                hết dự kiến: {analysis.top_option.payoff_date ?? "chưa xác định"}
              </p>
              <p>
                Nguồn trả nợ:{" "}
                {analysis.top_option.repayment_sources
                  .map((s) => `${s.record_id} (${fmtVnd(s.amount_vnd)}, ${s.expected_date})`)
                  .join("; ") || "chưa gắn được nguồn"}
              </p>
              <p className="risk">Ghi chú rủi ro: {analysis.top_option.risk_note}</p>
            </div>
          )}
          {analysis.vpbank_alternative && (
            <div className="card vpbank">
              <h3>Phương án VPBank gần nhất (§6.3)</h3>
              <p>
                {analysis.vpbank_alternative.ten_san_pham} (
                {analysis.vpbank_alternative.ma_san_pham}) —{" "}
                {fmtVnd(analysis.vpbank_alternative.amount_vnd)} — Điểm:{" "}
                {analysis.vpbank_alternative.score}/100
              </p>
              <p>{analysis.vpbank_alternative.reason_gap}</p>
            </div>
          )}
          <h3>Bảng xếp hạng phương án</h3>
          <table>
            <thead>
              <tr>
                <th>Sản phẩm</th>
                <th>Nhà cung cấp</th>
                <th>Số tiền</th>
                <th>Chi phí</th>
                <th>Điểm</th>
                <th>Sẵn sàng</th>
              </tr>
            </thead>
            <tbody>
              {analysis.ranked_options.map((o) => (
                <tr key={o.ma_san_pham}>
                  <td>{o.ma_san_pham}</td>
                  <td>{o.nha_cung_cap}</td>
                  <td>{fmtVnd(o.amount_vnd)}</td>
                  <td>{fmtVnd(o.estimated_cost_vnd)}</td>
                  <td>{o.score}</td>
                  <td>{o.ready ? "✓" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {analysis.ineligible_options.length > 0 && (
            <>
              <h3>Sản phẩm bị loại</h3>
              <ul className="mono-list">
                {analysis.ineligible_options.map((o) => (
                  <li key={o.ma_san_pham}>
                    {o.ma_san_pham}: [{o.first_rule_id}] {o.first_reason}
                  </li>
                ))}
              </ul>
            </>
          )}
          {creditFile && (
            <div className="card">
              <h3>Checklist hồ sơ — {creditFile.ten_san_pham}</h3>
              {creditFile.missing_documents.length ? (
                <ul className="mono-list">
                  {creditFile.missing_documents.map((d) => (
                    <li key={d} className="missing">
                      Thiếu: {d}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>Hồ sơ đã đầy đủ theo danh mục hiện có.</p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
