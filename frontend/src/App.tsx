import { useEffect, useRef, useState } from "react";
import {
  Activity, ArrowLeft, ArrowRight, Building2, ChartNoAxesCombined, Check, ChevronRight,
  ClipboardCheck, Columns3, FileSearch, LockKeyhole, PanelLeftClose,
  ShieldCheck, Sparkles,
} from "lucide-react";
import { Analysis, api, CONSENT_REQUIRED_EVENT, DISCLAIMER, NonCreditPlan, OptimizeResponse, setActiveCase, StressResult } from "./api";
import { ErrorNotice, Notice, Spinner } from "./components/ui";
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

type SavedScenario = StressResult["scenario"];

function readWorkspace() {
  const saved = window.history.state?.h4bWorkspace;
  const validTab = TABS.find(({ id }) => id === saved?.tab)?.id;
  const scenario = saved?.reviewScenario;
  return {
    smeId: typeof saved?.smeId === "string" && /^SME[0-9A-Z_]+$/.test(saved.smeId) ? saved.smeId : "SME0009",
    tab: validTab ?? "dashboard" as WorkspaceTab,
    // Survive a page reload: the stress scenario sent to review and the open review session.
    reviewScenario: scenario && typeof scenario.invoice_id === "string" && Number.isInteger(scenario.delay_days)
      ? scenario as SavedScenario : null,
    sessionId: typeof saved?.sessionId === "string" && /^RS-[0-9a-f]+$/.test(saved.sessionId) ? saved.sessionId as string : null,
    fundingPlan: Array.isArray(saved?.fundingPlan?.levers) ? saved.fundingPlan as NonCreditPlan : null,
  };
}

export default function App() {
  const [restoredWorkspace] = useState(readWorkspace);
  const [tab, setTab] = useState<WorkspaceTab>(restoredWorkspace.tab);
  const [visited, setVisited] = useState<Set<WorkspaceTab>>(new Set(["dashboard", restoredWorkspace.tab]));
  const [completed, setCompleted] = useState<Set<WorkspaceTab>>(new Set());
  const [smeId, setSmeId] = useState<string>(restoredWorkspace.smeId);
  const [consented, setConsented] = useState(false);
  const [consentChecking, setConsentChecking] = useState(true);
  const [granting, setGranting] = useState(false);
  const [revoked, setRevoked] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [grantError, setGrantError] = useState<unknown>(null);
  const [consentOpen, setConsentOpen] = useState(false);
  const [consentLost, setConsentLost] = useState(false);
  const [requestedTab, setRequestedTab] = useState<WorkspaceTab | null>(null);
  const [screenEpoch, setScreenEpoch] = useState(0);
  const [copilotOpen, setCopilotOpen] = useState(() => window.matchMedia("(min-width: 1281px)").matches);
  const [collapsed, setCollapsed] = useState(() => window.matchMedia("(max-width: 900px)").matches);
  const [reviewDirty, setReviewDirty] = useState(false);
  const [pendingProfile, setPendingProfile] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(restoredWorkspace.sessionId);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [nonCreditContext, setNonCreditContext] = useState<OptimizeResponse | null>(null);
  const [fundingPlan, setFundingPlan] = useState<NonCreditPlan | null>(restoredWorkspace.fundingPlan);
  const [fundingPlanVersion, setFundingPlanVersion] = useState(0);
  const [copilotResult, setCopilotResult] = useState<StressResult | null>(null);
  const [viewedScenario, setViewedScenario] = useState<StressResult | null>(null);
  const [manualDraft, setManualDraft] = useState<{ invoiceId: string | null; days: number } | null>(null);
  const [reviewScenario, setReviewScenario] = useState<StressResult["scenario"] | null>(restoredWorkspace.reviewScenario);
  const smeRef = useRef(smeId);
  const consentedRef = useRef(consented);
  consentedRef.current = consented;
  const requestInFlight = useRef(false);
  const consentVersion = useRef(0);
  const profile = DEMO_PROFILES.find((item) => item.id === smeId);
  const scope = analysis?.pham_vi_tu_van === "chi_vpbank" ? "VPBank"
    : analysis?.pham_vi_tu_van === "thi_truong" ? "Market" : profile?.scope;
  const tabIndex = TABS.findIndex((item) => item.id === tab);
  const showCopilot = tab === "stress" && copilotOpen;

  useEffect(() => {
    window.history.replaceState({ ...window.history.state, h4bWorkspace: { smeId, tab, reviewScenario, sessionId, fundingPlan } }, "");
  }, [smeId, tab, reviewScenario, sessionId, fundingPlan]);

  useEffect(() => {
    setActiveCase(smeId);
    let active = true;
    const version = consentVersion.current;
    setConsentChecking(true);
    void api.consentStatus(smeId).then((status) => {
      if (!active || smeRef.current !== smeId || consentVersion.current !== version) return;
      const scopes = new Set(status.granted_scopes);
      const granted = Object.keys(SCOPE).every((required) => scopes.has(required));
      setConsented(granted);
      setRevoked(!granted && status.any_revoked);
      if (!granted && smeId === restoredWorkspace.smeId && restoredWorkspace.tab !== "dashboard" && version === 0) {
        setConsentLost(true);
        setConsentOpen(true);
      }
    }).catch((error: unknown) => {
      if (active && smeRef.current === smeId && consentVersion.current === version) setGrantError(error);
    }).finally(() => {
      if (active && smeRef.current === smeId) setConsentChecking(false);
    });
    return () => { active = false; };
  }, [smeId]);

  // The server answered CONSENT_REQUIRED although the UI believed consent was recorded
  // (token expired/revoked, or a serverless instance without the record). Flip the UI back
  // to "not granted" and reopen the drawer so that the RM's confirmation records it again.
  useEffect(() => {
    const onConsentRequired = (event: Event) => {
      const target = (event as CustomEvent<{ smeId?: string }>).detail?.smeId;
      if (target && target !== smeRef.current) return;
      if (requestInFlight.current) return;
      if (!consentedRef.current) return;
      consentVersion.current += 1;
      setConsented(false);
      setNonCreditContext(null);
      setFundingPlan(null);
      setReviewScenario(null);
      setViewedScenario(null);
      setCopilotResult(null);
      setManualDraft(null);
      setConsentLost(true);
      setConsentOpen(true);
    };
    window.addEventListener(CONSENT_REQUIRED_EVENT, onConsentRequired);
    return () => window.removeEventListener(CONSENT_REQUIRED_EVENT, onConsentRequired);
  }, []);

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
      setRequestedTab(id);
      setConsentOpen(true);
      return;
    }
    setTab(id);
    // First visit to stress-test: open the AI assistant so chat is visible on every screen size.
    if (id === "stress" && !visited.has("stress")) setCopilotOpen(true);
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
      setRequestedTab(null);
      setReviewDirty(false);
      smeRef.current = normalized;
      setSmeId(normalized);
      setConsented(false);
      setConsentLost(false);
      setRevoked(false);
      setGrantError(null);
      setSessionId(null);
      setAnalysis(null);
      setNonCreditContext(null);
      setFundingPlan(null);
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
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    consentVersion.current += 1;
    setGranting(true);
    setGrantError(null);
    const recovering = consentLost && tab !== "dashboard";
    try {
      // Verify with the server even when the UI shows "granted": the record may live on
      // another instance or have expired. Only a server-side "all granted" skips the POST.
      const status = consented ? await api.consentStatus(smeId).catch(() => null) : null;
      if (!status?.all_granted) await api.grantConsent(smeId);
      setConsented(true);
      setRevoked(false);
      setConsentLost(false);
      complete("dashboard");
      setConsentOpen(false);
      if (recovering) {
        // Stay on the current step and reload it with the renewed consent.
        setScreenEpoch((value) => value + 1);
      } else {
        goTo(requestedTab ?? "diagnosis", true);
      }
      setRequestedTab(null);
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
      setConsentLost(false);
      setRequestedTab(null);
      setConsented(false);
      setRevoked(true);
      setCompleted(new Set());
      setVisited(new Set(["dashboard"]));
      setSessionId(null);
      setAnalysis(null);
      setNonCreditContext(null);
      setFundingPlan(null);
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

  const changeFundingPlan = (plan: NonCreditPlan | null) => {
    setFundingPlan(plan);
    setFundingPlanVersion((version) => version + 1);
    setAnalysis(null);
    setCopilotResult(null);
    setViewedScenario(null);
    setManualDraft(null);
    setReviewScenario(null);
    setCompleted((steps) => new Set([...steps].filter((step) => step !== "stress" && step !== "review")));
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
          <span className="workspace-logo"><img src="/iuus-logo.png" alt="IuuS" /></span>
          <span className="sidebar-copy"><strong>IuuS</strong><span>VPBank · Trợ lý vốn lưu động</span></span>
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
          <span className={consented ? "top-consent recorded" : "top-consent"}><span />{consented ? "Đã cấp quyền" : consentChecking ? "Đang kiểm tra quyền…" : "Chưa cấp quyền"}</span>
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
        <div className="workspace-screen" key={smeId + ":" + screenEpoch}>
          <div hidden={tab !== "dashboard"}>
            <Dashboard smeId={smeId} consented={consented} revoked={revoked} revoking={revoking}
              scope={scope} error={consented || revoked ? grantError : null} onOpen={openProfile} onRevoke={() => void revokeConsent()} />
          </div>
          {consented && visited.has("forecast") && <div hidden={tab !== "forecast"}>
            <Forecast smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onDiagnosis={() => goTo("diagnosis")} onComplete={() => complete("forecast")} />
          </div>}
          {consented && visited.has("diagnosis") && <div hidden={tab !== "diagnosis"}>
            <Diagnosis smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onComplete={() => complete("diagnosis")}
              onCompare={(result) => { if (result.sme_id === smeRef.current && consented) { setNonCreditContext(result); goTo("options"); } }} />
          </div>}
          {consented && visited.has("options") && <div hidden={tab !== "options"}>
            <Options smeId={smeId} consented={consented} onGoConsent={() => setConsentOpen(true)} onResult={(data) => { if (smeRef.current === smeId) { setAnalysis(data); complete("options"); } }}
              nonCreditContext={nonCreditContext?.sme_id === smeId ? nonCreditContext : null} fundingPlan={fundingPlan}
              onFundingPlan={changeFundingPlan} onClearNonCredit={() => setNonCreditContext(null)} />
          </div>}
          {consented && visited.has("stress") && <div hidden={tab !== "stress"}>
            <StressTest key={fundingPlanVersion} smeId={smeId} fundingPlan={fundingPlan} active={tab === "stress"} consented={consented} onGoConsent={() => setConsentOpen(true)}
              copilotResult={copilotResult} manualDraft={manualDraft} onReview={sendToReview}
              copilotOpen={showCopilot} onOpenCopilot={() => setCopilotOpen(true)} onScenarioViewed={setViewedScenario} onComplete={() => complete("stress")} />
          </div>}
          {consented && visited.has("review") && <div hidden={tab !== "review"}>
            <Review smeId={smeId} fundingPlan={fundingPlan} sessionId={sessionId} onSession={(id) => { if (smeRef.current === smeId) setSessionId(id); }}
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
        <Copilot key={smeId + ":" + fundingPlanVersion} smeId={smeId} fundingPlan={fundingPlan} viewedScenario={viewedScenario} onClose={() => setCopilotOpen(false)}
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
      {consentOpen && <Drawer title="Quyền truy cập hồ sơ" onClose={() => { if (!granting) { setConsentOpen(false); } }}>
        <div className="drawer-context"><Building2 size={20} /><div><strong>{profile?.name ?? smeId}</strong><p>{smeId} {scope && " · " + scope}</p></div></div>
        <dl className="drawer-facts">
          <div><dt>Phạm vi tư vấn</dt><dd>{scope ?? "Đối chiếu khi phân tích hồ sơ"}</dd></div>
          <div><dt>Trạng thái ủy quyền</dt><dd>{consented ? "Đã ghi nhận" : "Chưa ghi nhận"}</dd></div>
          <div><dt>Mục đích</dt><dd>Phân tích dòng tiền, đối chiếu điều kiện vay và kiểm tra nguồn trả nợ.</dd></div>
        </dl>
        <h3>Nguồn dữ liệu được phép</h3>
        <ul className="drawer-scopes">{Object.values(SCOPE).map((label) => <li key={label}><ShieldCheck size={18} />{label}</li>)}</ul>
        {consentLost && <Notice tone="warn" title="Cần xác nhận lại quyền truy cập">
          Máy chủ chưa ghi nhận quyền cho hồ sơ này (phiên đã hết hạn, đã thu hồi hoặc máy chủ vừa khởi động lại).
          Xác nhận lại để tiếp tục đúng bước đang làm.
        </Notice>}
        <p className="muted">Trong môi trường mô phỏng, RM ghi nhận xác nhận đã có sự đồng ý của khách hàng.</p>
        {grantError !== null && <ErrorNotice error={grantError} />}
        <div className="drawer-actions"><button type="button" onClick={() => void grantConsent()} disabled={granting}>
          {granting ? <Spinner label="Đang ghi nhận..." /> : consentLost ? "Xác nhận lại quyền truy cập" : consented ? "Tiếp tục phân tích" : "Xác nhận quyền và bắt đầu"} <ArrowRight size={17} />
        </button></div>
      </Drawer>}
    </div>
  );
}
