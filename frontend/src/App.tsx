import { useState } from "react";
import { DISCLAIMER } from "./api";
import Dashboard from "./screens/Dashboard";
import Forecast from "./screens/Forecast";
import Diagnosis from "./screens/Diagnosis";
import Options from "./screens/Options";
import StressTest from "./screens/StressTest";
import Review from "./screens/Review";

const TABS = [
  { id: "dashboard", label: "1. Dashboard" },
  { id: "forecast", label: "2. Dự báo 26 tuần" },
  { id: "diagnosis", label: "3. Chẩn đoán & Phi tín dụng" },
  { id: "options", label: "4. Phương án vay" },
  { id: "stress", label: "5. Stress-Test" },
  { id: "review", label: "6. RM Review & Approve" },
] as const;

type TabId = (typeof TABS)[number]["id"];

export default function App() {
  const [tab, setTab] = useState<TabId>("dashboard");
  const [smeId, setSmeId] = useState("SME0009");
  const [consented, setConsented] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);

  return (
    <div className="app">
      <header>
        <h1>AI Working Capital Decision Agent</h1>
        <p className="subtitle">
          Hỗ trợ RM tư vấn vốn lưu động có trách nhiệm — Hack4Biz S1 Round 2
        </p>
      </header>
      <div className="sme-bar">
        <label>Mã hồ sơ SME:</label>
        <input
          value={smeId}
          onChange={(e) => {
            setSmeId(e.target.value.trim());
            setConsented(false);
            setSessionId(null);
          }}
        />
        {consented && <span className="badge ok">Đã có consent</span>}
        {sessionId && <span className="badge info">Phiên review: {sessionId}</span>}
      </div>
      <nav>
        {TABS.map((t) => (
          <button
            key={t.id}
            className={tab === t.id ? "tab active" : "tab"}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>
      <main>
        {tab === "dashboard" && (
          <Dashboard smeId={smeId} consented={consented} onConsented={() => setConsented(true)} />
        )}
        {tab === "forecast" && <Forecast smeId={smeId} />}
        {tab === "diagnosis" && <Diagnosis smeId={smeId} />}
        {tab === "options" && <Options smeId={smeId} />}
        {tab === "stress" && <StressTest smeId={smeId} />}
        {tab === "review" && (
          <Review smeId={smeId} sessionId={sessionId} onSession={setSessionId} />
        )}
      </main>
      <footer>{DISCLAIMER}</footer>
    </div>
  );
}
