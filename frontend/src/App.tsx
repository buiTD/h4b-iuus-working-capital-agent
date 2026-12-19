import { useEffect, useRef, useState } from "react";
import {
  Activity, ArrowLeft, ArrowRight, Building2, ChartNoAxesCombined, Check, ChevronRight,
  ClipboardCheck, Columns3, FileSearch, LockKeyhole, PanelLeftClose,
  ShieldCheck, Sparkles,
} from "lucide-react";
import { Analysis, api, DISCLAIMER, StressResult } from "./api";
import { ErrorNotice, Spinner } from "./components/ui";
import Copilot from "./components/Copilot";
import Drawer from "./components/Drawer";
import Dashboard from "./screens/Dashboard";
import Forecast from "./screens/Forecast";
import Diagnosis from "./screens/Diagnosis";
import Options from "./screens/Options";
import StressTest from "./screens/StressTest";
import Review from "./screens/Review";
import { SCOPE } from "./labels";
import { DEMO_PROFILES, RM_ACCOUNT, WorkspaceTab } from "./workspace";

const TABS = [
  { id: "dashboard", label: "Hồ sơ & quyền truy cập", icon: Building2 },
  { id: "diagnosis", label: "Phân tích & Tối ưu", icon: FileSearch },
  { id: "forecast", label: "Dự báo dòng tiền", icon: ChartNoAxesCombined },
  { id: "options", label: "So sánh phương án", icon: Columns3 },
  { id: "stress", label: "Stress-test", icon: Activity },
  { id: "review", label: "RM duyệt", icon: ClipboardCheck },
] as const;

export default function App() {
  const [tab, setTab] = useState<WorkspaceTab>("dashboard");
  const [visited, setVisited] = useState<Set<WorkspaceTab>>(new Set(["dashboard"]));
  const [completed, setCompleted] = useState<Set<WorkspaceTab>>(new Set());
  const [smeId, setSmeId] = useState("SME0009");
  const [consented, setConsented] = useState(false);
  const [granting, setGranting] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [grantError, setGrantError] = useState<unknown>(null);
  const [consentOpen, setConsentOpen] = useState(false);
  const [copilotOpen, setCopilotOpen] = useState(() => window.matchMedia("(min-width: 1281px)").matches);
  const [collapsed, setCollapsed] = useState(() => window.matchMedia("(max-width: 900px)").matches);
  const [reviewDirty, setReviewDirty] = useState(false);
  const [pendingProfile, setPendingProfile] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [copilotResult, setCopilotResult] = useState<StressResult | null>(null);
  const [viewedScenario, setViewedScenario] = useState<StressResult | null>(null);
  const [manualDraft, setManualDraft] = useState<{ invoiceId: string | null; days: number } | null>(null);
  const [reviewScenario, setReviewScenario] = useState<StressResult["scenario"] | null>(null);
  const smeRef = useRef(smeId);
  const requestInFlight = useRef(false);
  const consentVersion = useRef(0);
  const profile = DEMO_PROFILES.find((item) => item.id === smeId);
  const scope = analysis?.pham_vi_tu_van === "chi_vpbank" ? "VPBank"
    : analysis?.pham_vi_tu_van === "thi_truong" ? "Market" : profile?.scope;
  const tabIndex = TABS.findIndex((item) => item.id === tab);
  const showCopilot = tab === "stress" && copilotOpen;

  useEffect(() => {
    let active = true;
    const version = consentVersion.current;
    void api.listConsents(smeId).then((records) => {
      if (!active || smeRef.current !== smeId || consentVersion.current !== version) return;
      const scopes = new Set(records.filter((record) => !record.revoked).flatMap((record) => record.scopes));
      const granted = Object.keys(SCOPE).every((required) => scopes.has(required));
      setConsented(granted);
      setRevoked(!granted && records.some((record) => record.revoked));
    }).catch((error: unknown) => {
      if (active && smeRef.current === smeId && consentVersion.current === version) setGrantError(error);
    });
    return () => { active = false; };
  }, [smeId]);

  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 1281px)");
    const narrow = window.matchMedia("(max-width: 900px)");
    const closeOnSmallScreen = () => { if (!desktop.matches) setCopilotOpen(false); };
    const resizeSidebar = () => setCollapsed(narrow.matches);
    desktop.addEventListener("change", closeOnSmallScreen);
    narrow.addEventListener("change", resizeSidebar);
    return () => {
      desktop.removeEventListener("change", closeOnSmallScreen);
      narrow.removeEventListener("change", resizeSidebar);
    };
  }, []);

  const complete = (id: WorkspaceTab) => {
    if (smeRef.current !== smeId) return;
    setCompleted((previous) => previous.has(id) ? previous : new Set(previous).add(id));
  };

  const goTo = (id: WorkspaceTab, authorized = consented) => {
    if (id !== "dashboard" && !authorized) {
      setConsentOpen(true);
      return;
    }
    setTab(id);
    setVisited((previous) => previous.has(id) ? previous : new Set(previous).add(id));
    window.scrollTo({ top: 0, behavior: "instant" });
  };

  const openProfile = (next: string, discardDraft = false) => {
    const normalized = next.trim().toUpperCase();
    if (!normalized || requestInFlight.current) return;
    if (normalized !== smeRef.current && reviewDirty && !discardDraft) {
      setPendingProfile(normalized);
      return;
    }
    if (normalized !== smeRef.current) {
      setReviewDirty(false);
      smeRef.current = normalized;
      setSmeId(normalized);
      setConsented(false);
      setRevoked(false);
      setGrantError(null);
      setSessionId(null);
      setAnalysis(null);
      setCopilotResult(null);
      setViewedScenario(null);
      setManualDraft(null);
      setReviewScenario(null);
      setCompleted(new Set());
      setVisited(new Set(["dashboard"]));
      setTab("dashboard");
    }
    setConsentOpen(true);
  };

  const grantConsent = async () => {
    if (consented) {
      setConsentOpen(false);
      goTo("diagnosis", true);
      return;
    }
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    consentVersion.current += 1;
    setGranting(true);
    setGrantError(null);
    try {
      await api.grantConsent(smeId);
      setConsented(true);
      setRevoked(false);
      complete("dashboard");
      setConsentOpen(false);
      goTo("diagnosis", true);
    } catch (error) {
      setGrantError(error);
    } finally {
      requestInFlight.current = false;
      setGranting(false);
    }
  };

  const revokeConsent = async () => {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    consentVersion.current += 1;
    setRevoking(true);
    setGrantError(null);
    try {
      await api.revokeCaseConsents(smeId);
      setConsented(false);
      setRevoked(true);
      setCompleted(new Set());
      setVisited(new Set(["dashboard"]));
      setSessionId(null);
      setAnalysis(null);
      setCopilotResult(null);
      setViewedScenario(null);
      setManualDraft(null);
      setReviewScenario(null);
      setReviewDirty(false);
      setTab("dashboard");
    } catch (error) {
      setGrantError(error);
    } finally {
      requestInFlight.current = false;
      setRevoking(false);
    }
  };

  const sendToReview = (result: StressResult) => {
    if (!consented) return;
    setReviewScenario(result.scenario);
    complete("stress");
    goTo("review");
    if (!window.matchMedia("(min-width: 1281px)").matches) setCopilotOpen(false);
  };

  return (
    <div className={["enterprise-shell", collapsed && "sidebar-collapsed", showCopilot && "copilot-open"].filter(Boolean).join(" ")}>
      <aside className="workspace-sidebar">
        <button type="button" className="workspace-brand" aria-label={collapsed ? "Mở rộng điều hướng" : "Thu gọn điều hướng"}
          title={collapsed ? "Mở rộng điều hướng" : "Thu gọn điều hướng"} aria-expanded={!collapsed}
          aria-controls="workspace-navigation" onClick={() => setCollapsed((current) => !current)}>
          <span className="workspace-logo"><img src="/vpbank-logo.jpg" alt="VPBank" /></span>
          <span className="sidebar-copy"><strong>VPBank</strong><span>IuuS · Trợ lý vốn lưu động</span></span>
          {!collapsed && (
            <span className="workspace-brand-indicator" aria-hidden="true">
              <PanelLeftClose size={16} />
            </span>
          )}
        </button>
        <nav id="workspace-navigation" className="workspace-navigation" aria-label="Các bước tư vấn">
          <p className="sidebar-copy nav-caption">QUY TRÌNH TƯ VẤN</p>
          {TABS.map(({ id, label, icon: Icon }) => {
            const locked = id !== "dashboard" && !consented;
            return (
              <button key={id} type="button" className={tab === id ? "workspace-link active" : "workspace-link"}
                onClick={() => {
                  goTo(id);
                  if (window.matchMedia("(max-width: 900px)").matches) setCollapsed(true);
                }} aria-label={label} aria-current={tab === id ? "step" : undefined}
                title={locked ? label + " · Cần xác nhận quyền truy cập" : label}>
                <Icon size={19} aria-hidden="true" />
                <span className="sidebar-copy">{label}</span>
                {completed.has(id) ? <Check className="nav-state" size={15} aria-label="Hoàn thành" />
                  : locked ? <LockKeyhole className="nav-state" size={13} aria-label="Cần xác nhận quyền truy cập" /> : null}
              </button>
            );
          })}
        </nav>
        <div className="workspace-sidebar-bottom">
          <div className="sidebar-sandbox"><ShieldCheck size={18} /><span className="sidebar-copy">Môi trường mô phỏng</span></div>
          <div className="sidebar-user" title={"RM đang phụ trách: " + RM_ACCOUNT.name}>
            <span className="rm-avatar online">{RM_ACCOUNT.initials}</span>
            <div className="sidebar-copy"><strong>{RM_ACCOUNT.name}</strong><span>RM · {RM_ACCOUNT.code}</span><span>{RM_ACCOUNT.unit}</span></div>
          </div>
        </div>
      </aside>

      <header className="workspace-topbar">
        <div className="workspace-breadcrumb" aria-label="Vị trí hiện tại"><span>Workspace</span><ChevronRight size={14} /><strong>{TABS[tabIndex].label}</strong></div>
        <div className="workspace-context">
          {profile && <span className="top-meta top-profile-name">{profile.name}</span>}
          <span className="top-context-id">{smeId}</span>
          <span className="top-meta"><span className="scope-token">{scope ?? "Chưa xác minh"}</span></span>
          <span className={consented ? "top-consent recorded" : "top-consent"}><span />{consented ? "Đã cấp quyền" : "Chưa cấp quyền"}</span>
          {sessionId && <span className="top-meta revision-chip" title={sessionId}>Có phiên review</span>}
          {tab === "stress" && <button type="button" className="copilot-toggle" aria-expanded={showCopilot} aria-controls="workspace-copilot" onClick={() => setCopilotOpen(!copilotOpen)}>
            <Sparkles size={16} /><span>Trợ lý Stress-test</span>
          </button>}
          <span className="top-rm" title="RM phụ trách hồ sơ — được ghi vào audit trail">
            <span className="rm-avatar">{RM_ACCOUNT.initials}</span><span><strong>{RM_ACCOUNT.name}</strong> <small>· {RM_ACCOUNT.code}</small></span>
          </span>
        </div>
      </header>

      <main className="workspace-main">
        <div className="workspace-screen" key={smeId}>
          <div hidden={tab !== "dashboard"}>
            <Dashboard smeId={smeId} consented={consented} revoked={revoked} revoking={revoking}
              scope={scope} error={consented || revoked ? grantError : null} onOpen={openProfile} onRevoke={() => void revokeConsent()} />
          </div>
          {visited.has("forecast") && <div hidden={tab !== "forecast"}>
            <Forecast smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onDiagnosis={() => goTo("diagnosis")} onComplete={() => complete("forecast")} />
          </div>}
          {visited.has("diagnosis") && <div hidden={tab !== "diagnosis"}>
            <Diagnosis smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onComplete={() => complete("diagnosis")} />
          </div>}
          {visited.has("options") && <div hidden={tab !== "options"}>
            <Options smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onResult={(data) => { if (smeRef.current === smeId) { setAnalysis(data); complete("options"); } }} />
          </div>}
          {visited.has("stress") && <div hidden={tab !== "stress"}>
            <StressTest smeId={smeId} active={tab === "stress"} consented={consented} onGoConsent={() => setConsentOpen(true)}
              copilotResult={copilotResult} manualDraft={manualDraft} onReview={sendToReview} onScenarioViewed={setViewedScenario} onComplete={() => complete("stress")} />
          </div>}
          {visited.has("review") && <div hidden={tab !== "review"}>
            <Review smeId={smeId} sessionId={sessionId} onSession={(id) => { if (smeRef.current === smeId) setSessionId(id); }}
              onGoConsent={() => setConsentOpen(true)} scenarioDraft={reviewScenario} onPublished={() => complete("review")} onDirtyChange={setReviewDirty} />
          </div>}
        </div>
        {tabIndex > 0 && <div className="workspace-actions">
          <button type="button" className="btn-secondary" onClick={() => goTo(TABS[tabIndex - 1].id)}><ArrowLeft size={16} /> {TABS[tabIndex - 1].label}</button>
          {tabIndex < TABS.length - 1 && <button type="button" onClick={() => goTo(TABS[tabIndex + 1].id)}>{TABS[tabIndex + 1].label} <ArrowRight size={16} /></button>}
        </div>}
        <footer className="workspace-disclaimer"><ShieldCheck size={15} /> {DISCLAIMER}</footer>
      </main>

      {visited.has("stress") && consented && <div id="workspace-copilot" className="workspace-copilot" hidden={!showCopilot}>
        <Copilot key={smeId} smeId={smeId} viewedScenario={viewedScenario} onClose={() => setCopilotOpen(false)}
          onStress={(result) => { setCopilotResult(result); goTo("stress"); setCopilotOpen(window.matchMedia("(min-width: 1281px)").matches); }}
          onManual={(draft) => { setManualDraft(draft); goTo("stress"); setCopilotOpen(window.matchMedia("(min-width: 1281px)").matches); }} />
      </div>}

      {pendingProfile && <Drawer title="Đổi hồ sơ đang xử lý" onClose={() => setPendingProfile(null)}>
        <p>Phiên RM Review của {smeId} có nội dung đang sửa. Các thay đổi chưa lưu sẽ mất khi mở hồ sơ {pendingProfile}.</p>
        <div className="actions">
          <button type="button" className="btn-secondary" onClick={() => setPendingProfile(null)}>Tiếp tục sửa</button>
          <button type="button" onClick={() => { openProfile(pendingProfile, true); setPendingProfile(null); }}>Chuyển hồ sơ</button>
        </div>
      </Drawer>}
      {consentOpen && <Drawer title="Quyền truy cập hồ sơ" onClose={() => { if (!granting) setConsentOpen(false); }}>
        <div className="drawer-context"><Building2 size={20} /><div><strong>{profile?.name ?? smeId}</strong><p>{smeId} {scope && " · " + scope}</p></div></div>
        <dl className="drawer-facts">
          <div><dt>Phạm vi tư vấn</dt><dd>{scope ?? "Đối chiếu khi phân tích hồ sơ"}</dd></div>
          <div><dt>Trạng thái ủy quyền</dt><dd>{consented ? "Đã ghi nhận" : "Chưa ghi nhận"}</dd></div>
          <div><dt>Mục đích</dt><dd>Phân tích dòng tiền, đối chiếu điều kiện vay và kiểm tra nguồn trả nợ.</dd></div>
        </dl>
        <h3>Nguồn dữ liệu được phép</h3>
        <ul className="drawer-scopes">{Object.values(SCOPE).map((label) => <li key={label}><ShieldCheck size={18} />{label}</li>)}</ul>
        <p className="muted">Trong môi trường mô phỏng, RM ghi nhận xác nhận đã có sự đồng ý của khách hàng.</p>
        {grantError !== null && <ErrorNotice error={grantError} />}
        <div className="drawer-actions"><button type="button" onClick={() => void grantConsent()} disabled={granting}>
          {granting ? <Spinner label="Đang ghi nhận..." /> : consented ? "Mở dự báo" : "Xác nhận quyền và bắt đầu"} <ArrowRight size={17} />
        </button></div>
      </Drawer>}
    </div>
  );
}
