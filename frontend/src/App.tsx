import { FormEvent, useRef, useState } from "react";
import { api, DISCLAIMER } from "./api";
import { ErrorNotice, Notice, Spinner } from "./components/ui";
import Dashboard from "./screens/Dashboard";
import Forecast from "./screens/Forecast";
import Diagnosis from "./screens/Diagnosis";
import Options from "./screens/Options";
import StressTest from "./screens/StressTest";
import Review from "./screens/Review";

const TABS = [
  { id: "dashboard", label: "Kết nối & Consent", hint: "Kiểm tra dữ liệu, ghi nhận đồng ý" },
  { id: "forecast", label: "Dự báo 26 tuần", hint: "Dòng tiền & nhu cầu vốn" },
  { id: "diagnosis", label: "Chẩn đoán", hint: "Nguyên nhân & phi tín dụng" },
  { id: "options", label: "Phương án vay", hint: "So sánh & ghép sản phẩm" },
  { id: "stress", label: "Stress-test", hint: "Kiểm tra nguồn trả nợ" },
  { id: "review", label: "RM duyệt", hint: "Review, duyệt & gửi KH" },
] as const;

type TabId = (typeof TABS)[number]["id"];

/** Demo profiles described in the project README. */
const DEMO_SMES = ["SME0009", "SME1091", "SME0007", "SME1305", "SME1339"];

export default function App() {
  const [tab, setTab] = useState<TabId>("dashboard");
  const [visited, setVisited] = useState<Set<TabId>>(new Set(["dashboard"]));
  const [smeId, setSmeId] = useState("SME0009");
  const [smeDraft, setSmeDraft] = useState("SME0009");
  const [consented, setConsented] = useState(false);
  const [granting, setGranting] = useState(false);
  const [grantError, setGrantError] = useState<unknown>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);

  const smeRef = useRef(smeId);
  smeRef.current = smeId;

  const tabIndex = TABS.findIndex((t) => t.id === tab);

  const goTo = (id: TabId) => {
    setTab(id);
    setVisited((prev) => (prev.has(id) ? prev : new Set(prev).add(id)));
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const applySme = (e?: FormEvent) => {
    e?.preventDefault();
    const next = smeDraft.trim().toUpperCase();
    setSmeDraft(next);
    if (!next || next === smeId) return;
    setSmeId(next);
    setConsented(false);
    setGrantError(null);
    setSessionId(null);
  };

  const grantConsent = async () => {
    setGranting(true);
    setGrantError(null);
    const target = smeId;
    try {
      await api.grantConsent(target);
      if (smeRef.current === target) setConsented(true);
    } catch (err) {
      if (smeRef.current === target) setGrantError(err);
    } finally {
      setGranting(false);
    }
  };

  const goConsent = () => goTo("dashboard");
  const smeDirty = smeDraft.trim().toUpperCase() !== smeId;

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <span />
            </span>
            <span className="brand-name">VPBank</span>
            <span className="brand-divider" aria-hidden="true" />
            <span className="brand-product">
              AI Working Capital Agent
              <small>Trợ lý tư vấn vốn lưu động cho RM</small>
            </span>
          </div>
          <form className="sme-switch" onSubmit={applySme}>
            <label htmlFor="sme-id">Hồ sơ SME</label>
            <input
              id="sme-id"
              list="demo-smes"
              value={smeDraft}
              onChange={(e) => setSmeDraft(e.target.value)}
              placeholder="VD: SME0009"
              autoComplete="off"
              spellCheck={false}
            />
            <datalist id="demo-smes">
              {DEMO_SMES.map((id) => (
                <option key={id} value={id} />
              ))}
            </datalist>
            <button type="submit" className="btn-light" disabled={!smeDirty}>
              Mở hồ sơ
            </button>
          </form>
        </div>
      </header>

      <div className="context-bar">
        <div className="context-inner">
          <span>
            Đang làm việc với <strong>{smeId}</strong>
          </span>
          {consented ? (
            <span className="badge ok">✓ Đã có consent dữ liệu</span>
          ) : (
            <span className="badge warn">Chưa có consent</span>
          )}
          {sessionId && <span className="badge info">Phiên review {sessionId}</span>}
        </div>
      </div>

      <nav className="stepper" aria-label="Các bước tư vấn">
        <ol>
          {TABS.map((t, i) => {
            const done = t.id === "dashboard" ? consented : false;
            const state = tab === t.id ? "active" : done ? "done" : "";
            return (
              <li key={t.id}>
                <button
                  type="button"
                  className={`step ${state}`}
                  aria-current={tab === t.id ? "step" : undefined}
                  title={`${t.label}: ${t.hint}`}
                  onClick={() => goTo(t.id)}
                >
                  <span className="step-num">{done && tab !== t.id ? "✓" : i + 1}</span>
                  <span className="step-text">
                    <span className="step-label">{t.label}</span>
                    <span className="step-hint">{t.hint}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      <main className="content">
        {tab !== "dashboard" && !consented && (
          <Notice
            tone="warn"
            title={`Chưa ghi nhận consent cho ${smeId}`}
            action={
              <button type="button" onClick={() => void grantConsent()} disabled={granting}>
                {granting ? <Spinner label="Đang ghi nhận..." /> : "Ghi nhận consent ngay"}
              </button>
            }
          >
            Hệ thống cần khách hàng đồng ý chia sẻ dữ liệu CIC, Core Banking và hóa đơn điện tử
            trước khi phân tích.
          </Notice>
        )}
        {tab !== "dashboard" && grantError !== null && <ErrorNotice error={grantError} />}

        {visited.has("dashboard") && (
          <div hidden={tab !== "dashboard"}>
            <Dashboard
              smeId={smeId}
              consented={consented}
              granting={granting}
              grantError={grantError}
              onGrant={grantConsent}
              onStart={() => goTo("forecast")}
            />
          </div>
        )}
        {visited.has("forecast") && (
          <div hidden={tab !== "forecast"}>
            <Forecast smeId={smeId} consented={consented} onGoConsent={goConsent} />
          </div>
        )}
        {visited.has("diagnosis") && (
          <div hidden={tab !== "diagnosis"}>
            <Diagnosis smeId={smeId} consented={consented} onGoConsent={goConsent} />
          </div>
        )}
        {visited.has("options") && (
          <div hidden={tab !== "options"}>
            <Options smeId={smeId} consented={consented} onGoConsent={goConsent} />
          </div>
        )}
        {visited.has("stress") && (
          <div hidden={tab !== "stress"}>
            <StressTest smeId={smeId} consented={consented} onGoConsent={goConsent} />
          </div>
        )}
        {visited.has("review") && (
          <div hidden={tab !== "review"}>
            <Review
              smeId={smeId}
              sessionId={sessionId}
              onSession={setSessionId}
              onGoConsent={goConsent}
            />
          </div>
        )}

        <div className="step-nav">
          {tabIndex > 0 ? (
            <button type="button" className="btn-secondary" onClick={() => goTo(TABS[tabIndex - 1].id)}>
              ← {TABS[tabIndex - 1].label}
            </button>
          ) : (
            <span />
          )}
          {tabIndex < TABS.length - 1 && (
            <button type="button" onClick={() => goTo(TABS[tabIndex + 1].id)}>
              Tiếp: {TABS[tabIndex + 1].label} →
            </button>
          )}
        </div>
      </main>

      <footer className="footer">
        <div className="footer-inner">
          <strong>Lưu ý:</strong> {DISCLAIMER}
        </div>
      </footer>
    </div>
  );
}
