import { useState } from "react";
import { api } from "../api";

interface Props {
  smeId: string;
  consented: boolean;
  onConsented: () => void;
}

export default function Dashboard({ smeId, consented, onConsented }: Props) {
  const [health, setHealth] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const checkHealth = async () => {
    setError("");
    try {
      const res = await fetch("/health");
      setHealth(await res.json());
    } catch (e) {
      setError(String(e));
    }
  };

  const grant = async () => {
    setLoading(true);
    setError("");
    try {
      await api.grantConsent(smeId);
      onConsented();
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <section>
      <h2>Dashboard phân tích</h2>
      <p>
        Bước khởi đầu: kiểm tra kết nối dataset và ghi nhận consent của khách hàng cho 3
        phạm vi dữ liệu (CIC, Core Banking, e-Invoice) trước khi phân tích.
      </p>
      <div className="card-row">
        <div className="card">
          <h3>Kết nối dữ liệu</h3>
          <button onClick={checkHealth}>Kiểm tra /health</button>
          {health && (
            <pre className="mono">{JSON.stringify(health, null, 2)}</pre>
          )}
        </div>
        <div className="card">
          <h3>Consent dữ liệu — {smeId}</h3>
          <p>
            Trạng thái:{" "}
            {consented ? (
              <span className="badge ok">Đã ghi nhận (cic, core_banking, e_invoice)</span>
            ) : (
              <span className="badge warn">Chưa có consent</span>
            )}
          </p>
          <button onClick={grant} disabled={loading || consented}>
            {consented ? "Đã ghi nhận" : "Ghi nhận consent đầy đủ"}
          </button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
