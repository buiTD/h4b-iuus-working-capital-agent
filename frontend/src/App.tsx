import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  Activity, ArrowLeft, ArrowRight, Bell, Building2, ChartNoAxesCombined, Check, ChevronRight,
  ClipboardCheck, Columns3, FileSearch, History as HistoryIcon, LayoutGrid, LockKeyhole, PanelLeftClose,
  ShieldCheck, Sparkles,
} from "lucide-react";
import { Analysis, api, ApiError, CONSENT_REQUIRED_EVENT, DISCLAIMER, forgetConsent, NonCreditPlan, OptimizeResponse,
  ReviewSnapshot, setActiveCase, SIGN_IN_REQUIRED_EVENT, StressResult, WorkspaceIdentity } from "./api";
import { ErrorNotice, Notice, Spinner } from "./components/ui";
import Copilot from "./components/Copilot";
import Drawer from "./components/Drawer";
import Dashboard from "./screens/Dashboard";
import Forecast from "./screens/Forecast";
import Diagnosis from "./screens/Diagnosis";
import Options from "./screens/Options";
import StressTest from "./screens/StressTest";
import Review from "./screens/Review";
import Portfolio from "./screens/Portfolio";
import WorkspaceLogin from "./screens/WorkspaceLogin";
import WorkspaceAdmin from "./screens/WorkspaceAdmin";
import History from "./screens/History";
import Alerts from "./screens/Alerts";
import CaseHandover from "./screens/CaseHandover";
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
const OVERVIEW = [
  { id: "portfolio", label: "Danh mục doanh nghiệp", icon: LayoutGrid },
  { id: "alerts", label: "Cảnh báo thay đổi", icon: Bell },
] as const;
const MANAGEMENT = [
  { id: "history", label: "Lịch sử tư vấn", icon: HistoryIcon },
  { id: "handover", label: "Bàn giao hồ sơ", icon: ClipboardCheck },
] as const;
const NAVIGATION = [...OVERVIEW, ...TABS, ...MANAGEMENT];

type SavedScenario = Pick<StressResult["scenario"], "invoice_id" | "delay_days">;

function readWorkspace(identity: WorkspaceIdentity) {
  const saved = window.history.state?.h4bWorkspace;
  const resumeCase = saved?.identity === identity.username && typeof saved?.smeId === "string"
    && /^SME[0-9A-Z_]+$/.test(saved.smeId) && (identity.role === "sandbox" || identity.cases.includes(saved.smeId));
  const validTab = resumeCase ? NAVIGATION.find(({ id }) => id === saved?.tab)?.id : undefined;
  const scenario = saved?.reviewScenario;
  return {
    smeId: resumeCase ? saved.smeId as string : identity.cases[0] ?? "",
    tab: validTab ?? "portfolio" as WorkspaceTab,
    // Survive a page reload: the stress scenario sent to review and the open review session.
    reviewScenario: resumeCase && scenario && typeof scenario.invoice_id === "string" && Number.isInteger(scenario.delay_days)
      ? scenario as SavedScenario : null,
    sessionId: resumeCase && typeof saved?.sessionId === "string" && /^RS-[0-9a-f]+$/.test(saved.sessionId) ? saved.sessionId as string : null,
    fundingPlan: resumeCase && Array.isArray(saved?.fundingPlan?.levers) ? saved.fundingPlan as NonCreditPlan : null,
  };
}

export default function App() {
  const [identity, setIdentity] = useState<WorkspaceIdentity | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [logoutFailed, setLogoutFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let mounted = true;
    const signedOut = () => { if (mounted) setIdentity(null); };
    window.addEventListener(SIGN_IN_REQUIRED_EVENT, signedOut);
    void api.identity().then((value) => { if (mounted) setIdentity(value); })
      .catch((failure: unknown) => {
        if (mounted && !(failure instanceof ApiError && failure.status === 401)) setError(failure);
      }).finally(() => { if (mounted) setReady(true); });
    return () => { mounted = false; window.removeEventListener(SIGN_IN_REQUIRED_EVENT, signedOut); };
  }, [retry]);
  const logout = () => {
    setSigningOut(true);
    setLogoutFailed(false);
    setIdentity(null);
    void api.logout().catch(() => setLogoutFailed(true)).finally(() => setSigningOut(false));
  };
  if (error !== null) return <main className="sign-in-shell"><div className="card sign-in-card">
    <ErrorNotice error={error} /><button type="button" onClick={() => { setError(null); setReady(false); setRetry((value) => value + 1); }}>Thử lại</button>
  </div></main>;
  if (!ready) return <main className="sign-in-shell"><Spinner label="Đang mở IuuS…" /></main>;
  if (!identity) return <WorkspaceLogin onSignIn={(value) => { setLogoutFailed(false); setIdentity(value); }}
    signingOut={signingOut} logoutFailed={logoutFailed} />;
  if (identity.role === "admin") return <WorkspaceAdmin identity={identity} onLogout={logout} />;
  if (identity.role !== "sandbox" && !identity.cases.length) {
    return <main className="single-workspace">
      <button type="button" className="btn-secondary" onClick={logout}>Đăng xuất</button>
      <Portfolio identity={identity} onOpen={() => undefined} />
    </main>;
  }
  return <AdvisoryWorkspace key={identity.username} identity={identity} onLogout={logout} />;
}

function AdvisoryWorkspace({ identity, onLogout }: { identity: WorkspaceIdentity; onLogout: () => void }) {
  const [restoredWorkspace] = useState(() => readWorkspace(identity));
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
  const [reviewQueue, setReviewQueue] = useState(false);
  const [pendingProfile, setPendingProfile] = useState<string | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(restoredWorkspace.sessionId);
  const [reviewKey, setReviewKey] = useState(0);
  const [alertTarget, setAlertTarget] = useState<string | null>(null);
  const [historyTarget, setHistoryTarget] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [nonCreditContext, setNonCreditContext] = useState<OptimizeResponse | null>(null);
  const [fundingPlan, setFundingPlan] = useState<NonCreditPlan | null>(restoredWorkspace.fundingPlan);
  const [fundingPlanVersion, setFundingPlanVersion] = useState(0);
  const [copilotResult, setCopilotResult] = useState<StressResult | null>(null);
  const [viewedScenario, setViewedScenario] = useState<StressResult | null>(null);
  const [manualDraft, setManualDraft] = useState<{ invoiceId: string | null; days: number } | null>(null);
  const [reviewScenario, setReviewScenario] = useState<SavedScenario | null>(restoredWorkspace.reviewScenario);
  const smeRef = useRef(smeId);
  const mainRef = useRef<HTMLElement>(null);
  const consentedRef = useRef(consented);
  consentedRef.current = consented;
  const requestInFlight = useRef(false);
  const consentVersion = useRef(0);
  const profile = DEMO_PROFILES.find((item) => item.id === smeId);
  const scope = analysis?.pham_vi_tu_van === "chi_vpbank" ? "VPBank"
    : analysis?.pham_vi_tu_van === "thi_truong" ? "Market" : profile?.scope;
  const tabIndex = TABS.findIndex((item) => item.id === tab);
  const showCopilot = tab === "stress" && copilotOpen;
  const canDraft = identity.role !== "reviewer";
  const signedIn = identity.role !== "sandbox";
  const accountName = signedIn ? identity.username : RM_ACCOUNT.name;
  const tabLabel = (id: WorkspaceTab) => {
    if (id === "review" && signedIn) return canDraft ? "Gửi & chốt tư vấn" : "Duyệt hồ sơ";
    if (id === "portfolio" && !canDraft) return "Danh mục duyệt hồ sơ";
    return NAVIGATION.find((item) => item.id === id)?.label ?? "";
  };

  useLayoutEffect(() => {
    mainRef.current?.scrollTo({ top: 0, behavior: "instant" });
  }, [tab, smeId]);

  useEffect(() => {
    window.history.replaceState({ ...window.history.state, h4bWorkspace: { identity: identity.username, smeId, tab, reviewScenario, sessionId, fundingPlan } }, "");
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
      if (!granted && smeId === restoredWorkspace.smeId
        && !["dashboard", "portfolio"].includes(restoredWorkspace.tab) && version === 0 && canDraft) {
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
      if (canDraft) setConsentOpen(true);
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
    if (id !== "dashboard" && id !== "portfolio" && !authorized) {
      if (!canDraft) { setTab("dashboard"); return; }
      setRequestedTab(id);
      setConsentOpen(true);
      return;
    }
    setTab(id);
    if (id === "stress" && !visited.has("stress")) {
      setCopilotOpen(window.matchMedia("(min-width: 641px)").matches);
    }
    setVisited((previous) => previous.has(id) ? previous : new Set(previous).add(id));
  };

  const openProfile = (next: string, discardDraft = false, queue = false) => {
    const normalized = next.trim().toUpperCase();
    if (!normalized || requestInFlight.current || (signedIn && !identity.cases.includes(normalized))) return;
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
      setConsentChecking(true);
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
    setTab(queue ? "history" : "dashboard");
    setReviewQueue(queue);
    if (queue) setHistoryTarget(null);
    if (canDraft) setConsentOpen(true);
  };

  const grantConsent = async () => {
    if (requestInFlight.current || !canDraft) return;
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

  const clearCaseAccess = () => {
    forgetConsent(smeId);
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
  };
  const revokeConsent = async () => {
    if (requestInFlight.current) return;
    requestInFlight.current = true;
    consentVersion.current += 1;
    setRevoking(true);
    setGrantError(null);
    try {
      await api.revokeCaseConsents(smeId);
      clearCaseAccess();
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

  const openHistorySession = (id: string, snapshot?: ReviewSnapshot) => {
    if (reviewDirty) return;
    setSessionId(id);
    setFundingPlan(snapshot?.non_credit ?? null);
    setFundingPlanVersion((version) => version + 1);
    const invoice = snapshot?.invoice_id;
    const days = snapshot?.delay_days;
    setReviewScenario(invoice && days ? { invoice_id: invoice, delay_days: days } : null);
    setReviewKey((value) => value + 1);
    goTo("review");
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
          {[[ "TỔNG QUAN", OVERVIEW ], [ "QUY TRÌNH TƯ VẤN", TABS ], [ "QUẢN LÝ HỒ SƠ", MANAGEMENT ]].map(([caption, entries]) =>
            typeof entries !== "string" && <div className="workspace-nav-group" key={String(caption)}>
            <p className="sidebar-copy nav-caption">{String(caption)}</p>
            {entries.map(({ id, icon: Icon }) => {
            const label = tabLabel(id);
            const locked = id !== "dashboard" && id !== "portfolio" && !consented;
            return (
              <button key={id} type="button" className={tab === id ? "workspace-link active" : "workspace-link"}
                onClick={() => {
                  if (id === "alerts") setAlertTarget(null);
                  if (id === "history") { setHistoryTarget(null); setReviewQueue(false); }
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
          })}</div>)}
        </nav>
        <div className="workspace-sidebar-bottom">
          <div className="sidebar-sandbox"><ShieldCheck size={18} /><span className="sidebar-copy">Môi trường mô phỏng</span></div>
          <div className="sidebar-user" title={accountName}>
            <span className="rm-avatar online">{signedIn ? accountName.slice(0, 2).toUpperCase() : RM_ACCOUNT.initials}</span>
            <div className="sidebar-copy"><strong>{accountName}</strong><span>{identity.role === "reviewer" ? "Người duyệt" : "RM"}</span></div>
          </div>
          {signedIn && <button type="button" className="workspace-link" onClick={onLogout}>Đăng xuất</button>}
        </div>
      </aside>

      <header className="workspace-topbar">
        <div className="workspace-breadcrumb" aria-label="Vị trí hiện tại"><span>Workspace</span><ChevronRight size={14} /><strong>{tabLabel(tab)}</strong></div>
        {tab !== "portfolio" && <div className="workspace-context">
          {profile && <span className="top-meta top-profile-name">{profile.name}</span>}
          <span className="top-context-id">{smeId}</span>
          <span className="top-meta"><span className="scope-token">{scope ?? "Chưa xác minh"}</span></span>
          <span className={consented ? "top-consent recorded" : "top-consent"}><span />{consented ? "Đã cấp quyền" : consentChecking ? "Đang kiểm tra quyền…" : "Chưa cấp quyền"}</span>
          {sessionId && <span className="top-meta revision-chip" title={sessionId}>Có phiên review</span>}
          {tab === "stress" && <button type="button" className="copilot-toggle" aria-expanded={showCopilot} aria-controls="workspace-copilot" onClick={() => setCopilotOpen(!copilotOpen)}>
            <Sparkles size={16} /><span>Trợ lý Stress-test</span>
          </button>}
          <span className="top-rm" title={accountName}>
            <span className="rm-avatar">{signedIn ? accountName.slice(0, 2).toUpperCase() : RM_ACCOUNT.initials}</span><span><strong>{accountName}</strong></span>
          </span>
        </div>}
      </header>

      <main ref={mainRef} className="workspace-main" tabIndex={0} aria-label="Nội dung hồ sơ">
        <div className="workspace-screen" key={smeId + ":" + screenEpoch}>
          {tab === "portfolio" && <Portfolio identity={identity} onOpen={openProfile}
            onOpenQueue={(sme) => openProfile(sme, false, true)} />}
          {tab === "dashboard" && <div>
            <Dashboard smeId={smeId} consented={consented} revoked={revoked} revoking={revoking}
              allowedProfiles={signedIn ? identity.cases : undefined} canManage={canDraft}
              scope={scope} error={consented || revoked ? grantError : null} onOpen={openProfile} onRevoke={() => void revokeConsent()} />
          </div>}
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
              copilotResult={copilotResult} manualDraft={manualDraft} onReview={sendToReview} canDraft={canDraft}
              onSavedReview={(saved) => {
                if (reviewDirty) return;
                const plan = saved.inputs.non_credit ?? null;
                if (plan !== fundingPlan) changeFundingPlan(plan);
                sendToReview(saved.result);
              }}
              copilotOpen={showCopilot} onOpenCopilot={() => setCopilotOpen(true)} onScenarioViewed={setViewedScenario} onComplete={() => complete("stress")} />
          </div>}
          {consented && visited.has("review") && <div hidden={tab !== "review"}>
            <Review key={reviewKey} identity={identity} smeId={smeId} fundingPlan={fundingPlan} sessionId={sessionId} onSession={(id) => { if (smeRef.current === smeId) setSessionId(id); }}
              onGoConsent={() => setConsentOpen(true)} scenarioDraft={reviewScenario} onPublished={() => complete("review")} onDirtyChange={setReviewDirty} />
          </div>}
          {tab === "history" && (consented
            ? <History smeId={smeId} canDraft={canDraft} reviewDirty={reviewDirty}
                pendingOnly={reviewQueue} target={historyTarget} onOpenReview={openHistorySession} />
            : consentChecking ? <Spinner label="Đang kiểm tra quyền hồ sơ…" />
              : <Notice title="Cần quyền truy cập hồ sơ" tone="warn">Nhờ RM xác nhận quyền truy cập để tiếp tục duyệt.</Notice>)}
          {consented && tab === "alerts" && <Alerts smeId={smeId} canManage={canDraft} target={alertTarget}
            onHistory={(reference) => { setHistoryTarget(reference); setReviewQueue(false); goTo("history"); }}
            onRevoke={() => { consentVersion.current += 1; clearCaseAccess(); }}
            onRecheck={(draft) => { if (draft) setManualDraft(draft); goTo(draft ? "stress" : "options"); }} />}
          {consented && tab === "handover" && <CaseHandover smeId={smeId} onSource={(source, reference) => {
            if (source === "history") { setHistoryTarget(reference); setReviewQueue(false); goTo("history"); }
            else if (source === "alerts") { setAlertTarget(reference); goTo("alerts"); }
            else goTo("forecast");
          }} />}
        </div>
        {tabIndex > 0 && <div className="workspace-actions">
          <button type="button" className="btn-secondary" onClick={() => goTo(TABS[tabIndex - 1].id)}><ArrowLeft size={16} /> {tabLabel(TABS[tabIndex - 1].id)}</button>
          {tabIndex < TABS.length - 1 && <button type="button" onClick={() => goTo(TABS[tabIndex + 1].id)}>{tabLabel(TABS[tabIndex + 1].id)} <ArrowRight size={16} /></button>}
        </div>}
        <footer className="workspace-disclaimer"><ShieldCheck size={15} /> {DISCLAIMER}</footer>
        {identity.workspace_storage === "temporary" && ["portfolio", "alerts", "history", "handover", "stress"].includes(tab)
          && <p className="workspace-disclaimer">Môi trường này lưu cảnh báo và kịch bản theo máy chủ tạm thời. Lưu dùng chung cần cấu hình PostgreSQL.</p>}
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
