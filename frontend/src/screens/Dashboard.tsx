import { useEffect, useState } from "react";
import { fmtDate } from "../api";
import { SCOPE } from "../labels";
import { ErrorNotice, Notice, ScreenHeader, Spinner } from "../components/ui";

interface Props {
  smeId: string;
  consented: boolean;
  granting: boolean;
  grantError: unknown;
  onGrant: () => Promise<void>;
  onStart: () => void;
}

interface Health {
  status?: string;
  as_of_date?: string;
  db_filename?: string;
  missing_tables?: string[];
  table_counts?: Record<string, number>;
}

const FLOW = [
  "Ghi nhận consent dữ liệu của khách hàng",
  "Xem dự báo dòng tiền 26 tuần và nhu cầu vốn",
  "Chẩn đoán nguyên nhân, thử các giải pháp không cần vay",
  "So sánh phương án vay và hồ sơ còn thiếu",
  "Stress-test nguồn trả nợ khi khoản thu về chậm",
  "RM review, duyệt và gửi bản tư vấn cho khách hàng",
];

export default function Dashboard({ smeId, consented, granting, grantError, onGrant, onStart }: Props) {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<unknown>(null);
  const [checking, setChecking] = useState(false);

  const checkHealth = async () => {
    setChecking(true);
    setHealthError(null);
    try {
      const res = await fetch("/health");
      const body = (await res.json()) as Health;
      setHealth(body);
    } catch (e) {
      setHealth(null);
      setHealthError(e instanceof SyntaxError ? new TypeError("bad gateway") : e);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    void checkHealth();
  }, []);

  const healthy = health?.status === "ok";
  const totalRows = health?.table_counts
    ? Object.values(health.table_counts).reduce((a, b) => a + b, 0)
    : 0;

  return (
    <section className="screen">
      <ScreenHeader
        step={1}
        title="Kết nối dữ liệu & Consent"
        description="Kiểm tra kết nối dataset và ghi nhận sự đồng ý của khách hàng trước khi phân tích."
      />

      <div className="grid-2">
        <div className="card">
          <div className="card-head">
            <h3>Kết nối dữ liệu</h3>
            <button type="button" className="btn-secondary btn-sm" onClick={() => void checkHealth()} disabled={checking}>
              {checking ? <Spinner label="Đang kiểm tra" /> : "Kiểm tra lại"}
            </button>
          </div>
          {healthError !== null && <ErrorNotice error={healthError} />}
          {health && (
            <>
              <div className="status-line">
                <span className={`dot ${healthy ? "ok" : "warn"}`} aria-hidden="true" />
                {healthy ? "Dữ liệu sẵn sàng" : "Dữ liệu chưa đầy đủ"}
              </div>
              <dl className="kv">
                <dt>Ngày chốt đánh giá</dt>
                <dd>{fmtDate(health.as_of_date)}</dd>
                <dt>Nguồn dữ liệu</dt>
                <dd>{health.db_filename ?? "—"}</dd>
                <dt>Số bảng / bản ghi</dt>
                <dd>
                  {Object.keys(health.table_counts ?? {}).length} bảng ·{" "}
                  {totalRows.toLocaleString("vi-VN")} bản ghi
                </dd>
              </dl>
              {health.missing_tables && health.missing_tables.length > 0 && (
                <Notice tone="warn" title="Thiếu bảng dữ liệu">
                  {health.missing_tables.join(", ")}
                </Notice>
              )}
              {health.table_counts && (
                <details className="details">
                  <summary>Chi tiết từng bảng</summary>
                  <table className="table compact">
                    <tbody>
                      {Object.entries(health.table_counts).map(([name, count]) => (
                        <tr key={name}>
                          <td className="mono-text">{name}</td>
                          <td className="num">{count.toLocaleString("vi-VN")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              )}
            </>
          )}
        </div>

        <div className={`card ${consented ? "card-success" : ""}`}>
          <div className="card-head">
            <h3>Consent dữ liệu · {smeId}</h3>
            {consented ? <span className="badge ok">✓ Đã ghi nhận</span> : <span className="badge warn">Chưa có</span>}
          </div>
          <p className="muted">Khách hàng đồng ý cho ngân hàng truy xuất các nguồn dữ liệu sau:</p>
          <ul className="check-list">
            {Object.entries(SCOPE).map(([key, label]) => (
              <li key={key} className={consented ? "ok" : ""}>
                {label}
              </li>
            ))}
          </ul>
          {grantError !== null && <ErrorNotice error={grantError} />}
          <div className="actions">
            {consented ? (
              <button type="button" onClick={onStart}>
                Bắt đầu phân tích →
              </button>
            ) : (
              <button type="button" onClick={() => void onGrant()} disabled={granting}>
                {granting ? <Spinner label="Đang ghi nhận..." /> : "Ghi nhận consent đầy đủ"}
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Quy trình tư vấn</h3>
        <ol className="flow-list">
          {FLOW.map((text, i) => (
            <li key={text}>
              <span className="flow-num">{i + 1}</span>
              {text}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
