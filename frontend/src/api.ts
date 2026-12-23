export const DISCLAIMER =
  "Dữ liệu mô phỏng phục vụ phân tích và tư vấn vốn lưu động; không phải kết quả thẩm định hay cam kết phê duyệt tín dụng.";

export interface WeeklyBalance {
  week: number;
  start: string;
  end: string;
  inflow_vnd: number;
  outflow_vnd: number;
  balance_vnd: number;
}

export interface DecisionBranch {
  branch: "1" | "2" | "3" | "4a" | "4b";
  name: string;
  condition: string;
  action: string;
  tenor_guidance: string;
  tenor_band_days: [number, number] | null;
  monitoring_only: boolean;
  subgroup: "" | "recover_slowly" | "dip_deeper";
}

export interface StructuralGate {
  margin_condition_met: boolean;
  need_exceeds_opex: boolean;
  gate_met: boolean;
  ebitda_negative_months: number;
  ebitda_corroborates: boolean;
  conflict: boolean;
  rm_review_required: boolean;
  note: string;
}

export interface ChecklistItem {
  ma_ho_so: string;
  ten_ho_so: string;
  trang_thai: string;
  source: "bank_retrieved" | "customer_supplied" | "unknown";
  missing: boolean;
}

export interface DataControlSummary {
  usd_accounts_excluded: number;
  vnd_accounts_reconciled: number;
  vnd_accounts_unreconciled: string[];
  rut_von_chu_entries: number;
  rut_von_chu_total_vnd: number;
  missing_critical_payment_date: boolean;
  missing_harvest_date: boolean;
  overdue_ar_count: number;
  overdue_ap_count: number;
}

export interface CashflowForecast {
  sme_id: string;
  opening_balance_vnd: number;
  weeks: WeeklyBalance[];
  lowest_balance_vnd: number;
  lowest_week: number;
  first_negative_week: number | null;
  negative_week_gaps: number[][];
  safety_buffer_vnd: number;
  factual_deficit_vnd: number;
  funding_need_13w_vnd: number;
  funding_need_26w_vnd: number;
  buffer_breach_weeks: number[];
  recovers_above_buffer_after_13w: boolean;
  decision_branch?: DecisionBranch | null;
  calculation?: {
    monthly_operating_expense_vnd: number;
    buffer_days: number;
    buffer_floor_vnd: number;
    buffer_rounding_vnd: number;
    funding_rounding_vnd: number;
  } | null;
  provenance?: { source_tables: string[]; record_ids: string[] };
}

export interface RepaymentSource {
  record_id: string;
  kind: string;
  expected_date: string;
  amount_vnd: number;
}

export interface ProductOption {
  ma_san_pham: string;
  nha_cung_cap: string;
  ten_san_pham: string;
  nhom: string;
  eligible: boolean;
  first_rule_id: string | null;
  first_reason: string;
  amount_vnd: number;
  residual_deficit_vnd: number;
  coverage_ratio: number;
  earliest_disbursement_date: string | null;
  draw_date: string | null;
  deadline_date: string | null;
  timely: boolean;
  tenor_days: number;
  days_used: number | null;
  annual_rate: number | null;
  estimated_cost_vnd: number | null;
  pricing_evidence?: {
    calculation_days: number; interest_rate_annual: number; fee_rate: number;
    interest_vnd: number; fee_vnd: number; uses_estimated_days: boolean;
  } | null;
  score_evidence?: {
    total: number; tenor_penalty_points: number;
    components: { metric: string; weight_percent: number; points: number }[];
  } | null;
  payoff_date: string | null;
  repayment_sources: RepaymentSource[];
  ready: boolean;
  score: number;
  reason_gap: string;
  improvement_conditions?: {
    cost_reduction_to_rank_first_vnd: number | null;
    target_cost_vnd: number | null;
    deadline_from: string | null;
    deadline_through: string | null;
    blockers: string[];
  } | null;
  risk_note: string;
  coverage_band: "shortlist" | "partial" | "insufficient" | "none";
  beyond_catalogue_tenor: boolean;
  buffer_breach_after_payoff: boolean;
  buffer_recovers_by_week26: boolean;
}

export interface Analysis {
  sme_id: string;
  loai_hinh: string;
  pham_vi_tu_van: string;
  decision: string;
  total_ar_vnd: number;
  total_ap_vnd: number;
  forecast: CashflowForecast;
  gross_margin_delta_pct: number;
  monthly_operating_shortfall_vnd: number;
  negative_ebitda_months: number;
  top_option: ProductOption | null;
  ranked_options: ProductOption[];
  ineligible_options: ProductOption[];
  vpbank_alternative: ProductOption | null;
  screening_counts?: {
    products_in_scope: number;
    appendix_a_passed: number;
    sizing_passed: number | null;
    repayment_ready: number;
  } | null;
  non_credit?: NonCreditPlan | null;
  non_credit_actions?: string[];
  missing_credit_docs: string[];
  stress_candidates: RepaymentSource[];
  scenario: {
    invoice_id: string;
    delay_days: number;
    original_date: string;
    revised_date: string;
    horizon_exceeded?: boolean;
  } | null;
  decision_branch?: DecisionBranch | null;
  structural_gate?: StructuralGate | null;
  data_controls?: DataControlSummary | null;
  checklist?: ChecklistItem[];
  disclaimer: string;
}

export interface Finding {
  code: string;
  severity: "info" | "warning" | "critical";
  title: string;
  detail: string;
  amount_vnd: number;
}

export interface Lever {
  lever: "thu_som_cong_no" | "dan_no_ncc" | "von_chu";
  title: string;
  description: string;
  potential_amount_vnd: number;
  params: {
    invoice_ids?: string[];
    discount_pct?: number;
    bill_ids?: string[];
    extra_days?: number;
    amount_vnd?: number;
  };
}

export interface PainCode {
  code: string;
  name: string;
  matched: boolean;
  severity: "info" | "warning" | "critical";
  detail: string;
}

export interface PayrollUrgency {
  payroll_date: string;
  days_until: number;
  amount_vnd: number;
  urgent: boolean;
}

export interface DiagnosisReport {
  sme_id: string;
  funding_need_13w_vnd: number;
  funding_need_26w_vnd: number;
  first_negative_week: number | null;
  safety_buffer_vnd: number;
  findings: Finding[];
  levers: Lever[];
  pain_codes: PainCode[];
  payroll_urgency: PayrollUrgency | null;
  anchor_buyers: number;
}

export type NonCreditPlan = { levers: Record<string, unknown>[] };

export interface OptimizeResponse {
  sme_id: string;
  non_credit?: NonCreditPlan | null;
  funding_need_before_26w_vnd: number;
  funding_need_after_26w_vnd: number;
  reduction_vnd: number;
  delta_vnd?: number;
  direction?: "increased" | "decreased" | "unchanged";
  payables_after_horizon?: { bill_id: string; amount_vnd: number; revised_due_date: string }[];
  applied_levers: string[];
  forecast_after: CashflowForecast;
}

export interface Adjustment {
  action: string;
  detail: string;
  suggested_amount_vnd: number | null;
  suggested_product: string | null;
}

export interface StressComparison {
  baseline_lowest_balance_vnd: number;
  stressed_lowest_balance_vnd: number;
  lowest_balance_delta_vnd: number;
  baseline_lowest_week: number;
  stressed_lowest_week: number;
  baseline_first_negative_week: number | null;
  stressed_first_negative_week: number | null;
  baseline_funding_need_13w_vnd: number;
  stressed_funding_need_13w_vnd: number;
  funding_need_13w_delta_vnd: number;
  baseline_funding_need_26w_vnd: number;
  stressed_funding_need_26w_vnd: number;
  funding_need_26w_delta_vnd: number;
  baseline_top_product: string | null;
  stressed_top_product: string | null;
  baseline_top_amount_vnd: number | null;
  stressed_top_amount_vnd: number | null;
  baseline_repayment_total_vnd: number;
  stressed_repayment_total_vnd: number;
  repayment_total_delta_vnd: number;
}

export interface AffectedRepaymentSource {
  record_id: string;
  kind: "accounts_receivable" | "sales_orders";
  original_date: string;
  revised_date: string | null;
  amount_vnd: number;
  impact: "delayed" | "dropped" | "retained" | "added";
  detail: string;
}

export interface RepaymentBreakdown {
  draw_date: string;
  payoff_date: string;
  week_end: string;
  opening_balance_vnd: number;
  inflow_vnd: number;
  outflow_vnd: number;
  principal_vnd: number;
  cost_vnd: number;
  before_payment_vnd: number;
  after_payment_vnd: number;
  lowest_after_payment_vnd: number;
  safety_buffer_vnd: number;
  funding_gap_vnd: number;
}

export interface StressResult {
  stressed_top?: ProductOption | null;
  scenario: {
    invoice_id: string;
    delay_days: number;
    original_date: string;
    revised_date: string;
    base_lowest_balance_vnd: number;
    base_funding_need_vnd: number;
    horizon_exceeded?: boolean;
  };
  baseline_decision: string;
  stressed_decision: string;
  repayment_broken: boolean;
  repayment_status?: "safe" | "broken" | "no_baseline_plan" | "insufficient_evidence" | "not_applicable";
  risk_increased: boolean;
  mapping_status?: "verified" | "horizon_exceeded";
  comparison: StressComparison | null;
  baseline_repayment?: RepaymentBreakdown | null;
  original_under_stress?: RepaymentBreakdown | null;
  recalculated_repayment?: RepaymentBreakdown | null;
  affected_repayment_sources: AffectedRepaymentSource[];
  non_credit_alternatives: Lever[];
  adjustments: Adjustment[];
  retest_attempts?: {
    product_id: string;
    amount_vnd: number;
    payoff_date: string | null;
    feasible: boolean;
    reason: string;
    repayment_source_ids: string[];
  }[];
  stressed_analysis: Analysis;
}

export interface StressPresetResult {
  sme_id: string;
  invoice_id: string;
  presets: number[];
  results: StressResult[];
}

export interface ManualFallbackOption {
  reason: string;
  endpoint: string;
  suggested_invoice_id: string | null;
  suggested_delay_days: number;
  candidate_invoice_ids: string[];
}

export interface SuggestedScenario {
  label: string;
  prompt: string;
  invoice_id: string;
  delay_days: number;
  amount_vnd: number;
  expected_date: string;
}

interface ModelUsage {
  provider: string;
  model: string;
  prompt_bytes: number;
  input_tokens: number | null;
  output_tokens: number | null;
  output_limit_tokens?: number | null;
  cached_input_tokens: number | null;
  cache_total_input_tokens?: number | null;
  candidate_count: number;
  policy_excerpt_count: number;
  includes_previous_scenario: boolean;
}

export interface ScenarioTrace {
  trace_id: string;
  sme_id: string;
  question_masked: string;
  mode: string;
  status: string;
  model_name: string;
  action: string;
  parsed_invoice_id: string | null;
  parsed_delay_days: number | null;
  repayment_broken: boolean | null;
  risk_increased: boolean | null;
  error_detail: string | null;
  latency_ms: number;
  created_at: string;
  model_usage?: ModelUsage | null;
}

export interface ChatResponse {
  action: string;
  reply: string;
  llm_used: boolean;
  fallback_reason?: "not_configured" | "timeout" | "provider_error" | "invalid_output" | "scenario_mismatch" | null;
  trace_id?: string | null;
  trace_mode?: string;
  trace_status?: string;
  model_usage?: ModelUsage | null;
  timed_out?: boolean;
  manual_fallback?: ManualFallbackOption | null;
  stress_result?: StressResult | null;
  diagnosis?: DiagnosisReport | null;
  optimization?: OptimizeResponse | null;
  clarification?: {
    candidate_invoice_ids: string[];
    invoice_id: string | null;
    delay_days: number | null;
    invoice_choices?: { invoice_id: string; amount_vnd: number; expected_date: string }[];
  } | null;
  tool_runs?: string[];
  references?: { id: string; title: string; excerpt: string; source: string }[];
}

export interface AdvisoryScenarioContext {
  sme_id: string;
  invoice_id: string;
  delay_days: number | null;
}

export interface AdvisoryCacheDashboard {
  window_minutes: number;
  refreshed_at: string;
  sample_limited: boolean;
  models: {
    provider: string;
    model: string;
    observed_calls: number;
    measured_calls: number;
    hit_calls: number;
    input_tokens: number;
    cached_input_tokens: number;
  }[];
}

export interface CreditFile {
  ma_san_pham: string;
  ten_san_pham: string;
  missing_documents: string[];
  available_documents: string[];
}

export interface AuditEntry {
  actor: string;
  action: string;
  reason: string;
  revision_no: number;
  created_at: string;
}

export interface ReviewSession {
  session_id: string;
  sme_id: string;
  status: "draft" | "in_review" | "returned" | "approved" | "published";
  current_revision: number;
  approved_revision: number | null;
  published_revision: number | null;
  created_at: string;
  created_by: string;
  revisions: ReviewRevision[];
  audit_trail: AuditEntry[];
  current_payload: {
    analysis?: { top_option?: ProductOption | null; decision?: string; forecast?: CashflowForecast; missing_credit_docs?: string[]; non_credit_actions?: string[] };
    overrides?: { amount_vnd?: number; ma_san_pham?: string };
    scenario?: { invoice_id?: string; delay_days?: number; non_credit?: NonCreditPlan } | null;
  };
}

export interface ReviewSnapshot {
  decision: string | null;
  funding_need_vnd: number | null;
  safety_buffer_vnd: number | null;
  product_id: string | null;
  amount_vnd: number | null;
  estimated_cost_vnd: number | null;
  payoff_date: string | null;
  ready: boolean | null;
  invoice_id: string | null;
  delay_days: number | null;
  original_collection_date: string | null;
  revised_collection_date: string | null;
  non_credit: NonCreditPlan | null;
  non_credit_actions: string[];
  missing_documents: string[];
}

export interface ReviewRevision {
  revision_id: string;
  revision_no: number;
  note: string;
  created_by: string;
  created_at: string;
  snapshot: ReviewSnapshot;
}

export type WorkspaceIdentity = {
  username: string; role: "sandbox" | "rm" | "reviewer" | "admin"; cases: string[];
  workspace_storage: "shared" | "temporary" | "local";
};
export interface AssignedAccount {
  username: string;
  role: "rm" | "reviewer";
  cases: string[];
}
export type PortfolioCase = {
  sme_id: string; consented: boolean; funding_need_vnd: number | null; unavailable: boolean;
  shortage_within_30_days: boolean | null; awaiting_review: boolean | null;
  missing_documents: boolean | null; repayment_warning: boolean | null; open_alerts: number | null;
};
export interface PortfolioData {
  assigned: number; offset: number; next_offset: number | null; visible_financial_cases: number;
  shortage_within_30_days: number; awaiting_review: number; missing_documents: number;
  repayment_warning: number; needs_reassessment: number; cases: PortfolioCase[];
}
export type EventKind = "invoice_delayed" | "payment_received" | "unexpected_expense" | "revenue_decline" |
  "credit_changed" | "document_expired" | "consent_revoked";
export interface MonitoringEvent {
  kind: EventKind; invoice_id?: string; delay_days?: number; amount_vnd?: number; week?: number;
  percent?: number; credit_group?: number; document_code?: string;
}
export interface WorkspaceAlert {
  alert_id: string; created_at: string; actor: string;
  event: MonitoringEvent; severity: "critical" | "high" | "medium" | "low"; explanation: string;
  baseline_session: string | null; baseline_revision: number | null;
  before: ReviewSnapshot | null; after: ReviewSnapshot | null;
  funding_delta_vnd: number | null; cost_delta_vnd: number | null;
  prior_amount_shortfall_vnd?: number | null;
  resolved_by: string | null; resolved_at: string | null;
}
export interface ScenarioInputs { invoice_id: string; delay_days: number; non_credit?: NonCreditPlan | null }
export interface SavedScenario {
  scenario_id: string; created_at: string; actor: string; inputs: ScenarioInputs; result: StressResult;
}
export interface ProductivityData {
  started_sessions: number; published_sessions: number; median_elapsed_minutes: number | null;
  revisions: number; ai_traces_in_sample: number; provider_calls_in_sample: number; sample_limit: number;
}
export type HandoverMode = "summary" | "changes" | "pending" | "handover";
export interface HandoverData {
  mode: HandoverMode; llm_used: boolean;
  facts: { source: "analysis" | "alerts" | "history"; reference: string; text: string }[];
}

export interface ReviewConfirmations {
  funding_and_repayment: boolean;
  risks_and_documents: boolean;
  customer_summary: boolean;
}

export interface CustomerAdvisory {
  session_id: string;
  sme_id: string;
  status: "approved" | "published";
  exported_revision_no: number;
  revision_id: string;
  approved_by: string;
  approved_at: string;
  published_by: string | null;
  published_at: string | null;
  decision: string;
  funding_need_13w_vnd: number;
  funding_need_26w_vnd: number;
  factual_deficit_vnd: number;
  safety_buffer_vnd: number;
  recommended_product: (ProductOption & { original_amount_vnd?: number | null }) | null;
  repayment_sources: RepaymentSource[];
  vpbank_alternative: ProductOption | null;
  scenario_applied: { invoice_id: string; delay_days: number } | null;
  rm_note: string;
  missing_documents: string[];
  available_documents: string[];
  decision_rationale?: string;
  customer_next_steps?: string[];
  non_credit_actions?: string[];
  disclaimer: string;
}

export class ApiError extends Error {
  status: number;
  code: string;
  /** Finer-grained cause for REVIEW_WORKFLOW_ERROR (BANNED_PHRASE, NO_CHANGE, ...). */
  reasonCode: string;

  constructor(status: number, code: string, message: string, reasonCode = "") {
    super(`${status}: ${message}`);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.reasonCode = reasonCode;
  }
}

function detailToText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        if (d && typeof d === "object" && "msg" in d) {
          const loc = Array.isArray((d as { loc?: unknown[] }).loc)
            ? (d as { loc: unknown[] }).loc.filter((p) => p !== "body").join(".")
            : "";
          return loc ? `${loc}: ${(d as { msg: string }).msg}` : (d as { msg: string }).msg;
        }
        return String(d);
      })
      .join("; ");
  }
  if (detail && typeof detail === "object") return JSON.stringify(detail);
  return "";
}

/* ------------------------------------------------------------------------------------------
 * Signed state tokens (serverless resilience).
 *
 * On Vercel each serverless instance has its own /tmp database, so consent or a review
 * session recorded on one instance is unknown to the next one. The backend returns signed,
 * PII-free tokens; the browser keeps them for this tab (sessionStorage) and sends them back
 * so any instance can verify consent (X-H4B-Consent) and rebuild a review session
 * (X-H4B-Review-State).
 * ---------------------------------------------------------------------------------------- */
export const CONSENT_HEADER = "X-H4B-Consent";
export const REVIEW_STATE_HEADER = "X-H4B-Review-State";
export const CONSENT_REQUIRED_EVENT = "h4b:consent-required";
export const SIGN_IN_REQUIRED_EVENT = "h4b:sign-in-required";

const CONSENT_KEY = (smeId: string) => `h4b.consent.${smeId.trim().toUpperCase()}`;
const REVIEW_KEY = "h4b.review-states";
const SIGN_IN_KEY = "h4b.workspace-sign-in";
let activeCase = "";
const tabStorageFallback = new Map<string, string>();

function storageGet(key: string): string | null {
  try { return window.sessionStorage.getItem(key); } catch { return tabStorageFallback.get(key) ?? null; }
}
function storageSet(key: string, value: string | null) {
  if (value === null) tabStorageFallback.delete(key);
  else tabStorageFallback.set(key, value);
  try {
    if (value === null) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, value);
  } catch { /* Retain state for this open page when browser storage is blocked. */ }
}

type ReviewStates = Record<string, { sme: string; token: string; at: number }>;
function readReviewStates(): ReviewStates {
  try { return JSON.parse(storageGet(REVIEW_KEY) ?? "{}") as ReviewStates; } catch { return {}; }
}
function rememberReviewState(session: { session_id?: unknown; sme_id?: unknown; state_token?: unknown }) {
  if (typeof session.session_id !== "string" || typeof session.state_token !== "string") return;
  const states = readReviewStates();
  states[session.session_id] = { sme: String(session.sme_id ?? ""), token: session.state_token, at: Date.now() };
  const recent = Object.entries(states).sort((a, b) => b[1].at - a[1].at).slice(0, 20);
  storageSet(REVIEW_KEY, JSON.stringify(Object.fromEntries(recent)));
}

/** Tell the API client which case the RM is working on (its consent token is sent). */
export function setActiveCase(smeId: string) { activeCase = smeId.trim().toUpperCase(); }
export function consentToken(smeId: string): string | null { return storageGet(CONSENT_KEY(smeId)); }
export function forgetConsent(smeId: string) { storageSet(CONSENT_KEY(smeId), null); }
export function forgetSignIn() {
  storageSet(SIGN_IN_KEY, null);
  storageSet(REVIEW_KEY, null);
}

function caseForRequest(path: string): string {
  const caseFromPath = /\/(SME[0-9A-Z_]+)(?:[/?]|$)/i.exec(path)?.[1] ?? /[?&]sme_id=([^&]+)/.exec(path)?.[1];
  return decodeURIComponent(caseFromPath ?? activeCase).toUpperCase();
}

function stateHeaders(path: string, smeId: string): Record<string, string> {
  const headers: Record<string, string> = {};
  const consent = smeId ? consentToken(smeId) : null;
  if (consent) headers[CONSENT_HEADER] = consent;
  const authorization = currentAuthorization();
  if (authorization) headers.Authorization = authorization;
  if (path.includes("/review/sessions/")) {
    const states = readReviewStates();
    const sessionId = /\/review\/sessions\/([^/?]+)/.exec(path)?.[1];
    const tokens = sessionId ? [states[decodeURIComponent(sessionId)]?.token] : [];
    const present = tokens.filter((token): token is string => Boolean(token));
    if (present.length) headers[REVIEW_STATE_HEADER] = present.join(",");
  }
  return headers;
}

function currentAuthorization() {
  const token = storageGet(SIGN_IN_KEY);
  return token ? `Bearer ${token}` : null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const requestedCase = caseForRequest(path);
  const headers = new Headers({ "Content-Type": "application/json", ...stateHeaders(path, requestedCase) });
  new Headers(init?.headers).forEach((value, name) => headers.set(name, value));
  const res = await fetch(path, {
    ...init,
    headers,
  });
  if (!res.ok) {
    let detail = res.statusText;
    let code = "";
    let reasonCode = "";
    let smeId = "";
    try {
      const body = await res.json();
      code = typeof body.error === "string" ? body.error : "";
      reasonCode = typeof body.reason_code === "string" ? body.reason_code : "";
      smeId = typeof body.sme_id === "string" ? body.sme_id : "";
      detail = detailToText(body.detail) || code || detail;
    } catch {
      /* keep statusText */
    }
    if (res.status === 403 && code === "CONSENT_REQUIRED") {
      // The token is expired/revoked or the instance restarted: let the app ask again.
      const target = (smeId || requestedCase).toUpperCase();
      // A late response belongs to the token sent with that request, not a newer grant.
      if (target && consentToken(target) === headers.get(CONSENT_HEADER)
        && headers.get("Authorization") === currentAuthorization()) {
        forgetConsent(target);
        window.dispatchEvent(new CustomEvent(CONSENT_REQUIRED_EVENT, { detail: { smeId: target } }));
      }
    }
    if (res.status === 401 && path !== "/api/v1/auth/session"
      && headers.get("Authorization") === currentAuthorization()) {
      forgetSignIn();
      window.dispatchEvent(new Event(SIGN_IN_REQUIRED_EVENT));
    }
    throw new ApiError(res.status, code, detail, reasonCode);
  }
  const data = (await res.json()) as T;
  if (headers.get("Authorization") === currentAuthorization()) {
    if (Array.isArray(data)) data.forEach((item) => item && typeof item === "object" && rememberReviewState(item));
    else if (data && typeof data === "object") rememberReviewState(data as Record<string, unknown>);
  }
  return data;
}

export interface ConsentRecordOut {
  consent_id: string;
  sme_id: string;
  scopes: string[];
  revoked: boolean;
}

export interface ConsentGrantOut extends ConsentRecordOut {
  consent_token: string;
  consent_token_expires_in: number;
}

export interface ConsentStatus {
  sme_id: string;
  granted_scopes: string[];
  missing_scopes: string[];
  all_granted: boolean;
  any_revoked: boolean;
  consent_mode: "store" | "token";
}

export const api = {
  authConfig: () => request<{ login_required: boolean; shared_database: boolean }>("/api/v1/auth/config"),
  identity: () => request<WorkspaceIdentity>("/api/v1/auth/me"),
  login: async (username: string, password: string) => {
    const response = await request<{ token: string; identity?: WorkspaceIdentity }>("/api/v1/auth/session", {
      method: "POST", body: JSON.stringify({ username, password }),
    });
    storageSet(SIGN_IN_KEY, response.token);
    return response.identity ?? request<WorkspaceIdentity>("/api/v1/auth/me");
  },
  logout: async () => {
    const response = request("/api/v1/auth/session", {
      method: "DELETE", keepalive: true, signal: AbortSignal.timeout(8_000),
    });
    forgetSignIn();
    try { await response; }
    catch (failure) {
      if (!(failure instanceof ApiError && failure.status === 401)) throw failure;
    }
  },
  assignments: () => request<AssignedAccount[]>("/api/v1/auth/assignments", { cache: "no-store" }),
  assign: (username: string, sme_id: string) =>
    request<{ assigned: boolean }>("/api/v1/auth/assignments", {
      method: "POST", body: JSON.stringify({ username, sme_id }),
    }),
  portfolio: (offset: number, caseIds: readonly string[], signal?: AbortSignal) => {
    const tokens = caseIds.slice(offset, offset + 8).map(consentToken).filter(Boolean).join(",");
    return request<PortfolioData>(`/api/v1/workspace/portfolio?limit=8&offset=${offset}`, {
      headers: { [CONSENT_HEADER]: tokens }, signal,
    });
  },
  savedScenarios: (smeId: string) => request<SavedScenario[]>(`/api/v1/workspace/${smeId}/scenarios`),
  saveScenario: (smeId: string, inputs: ScenarioInputs) =>
    request<SavedScenario>(`/api/v1/workspace/${smeId}/scenarios`, {
      method: "POST", body: JSON.stringify(inputs),
    }),
  workspaceAlerts: (smeId: string, signal?: AbortSignal) =>
    request<WorkspaceAlert[]>(`/api/v1/workspace/${smeId}/alerts`, { signal }),
  simulateEvent: (smeId: string, event: MonitoringEvent) =>
    request<WorkspaceAlert>(`/api/v1/workspace/${smeId}/events`, {
      method: "POST", body: JSON.stringify(event),
    }),
  acknowledgeAlert: (smeId: string, alertId: string) =>
    request<WorkspaceAlert>(`/api/v1/workspace/${smeId}/alerts/${alertId}/acknowledge`, { method: "POST" }),
  productivity: (smeId: string) => request<ProductivityData>(`/api/v1/workspace/${smeId}/productivity`),
  handover: (smeId: string, mode: HandoverMode) =>
    request<HandoverData>(`/api/v1/workspace/${smeId}/handover?mode=${mode}`, { method: "POST" }),
  grantConsent: async (smeId: string) => {
    const record = await request<ConsentGrantOut>("/api/v1/consent", {
      method: "POST",
      body: JSON.stringify({
        sme_id: smeId,
        scopes: ["cic", "core_banking", "e_invoice"],
        granted_by: "rm_demo",
        channel: "rm_ui",
      }),
    });
    if (!record.consent_token) throw new Error("Máy chủ chưa trả mã xác nhận quyền truy cập. Hãy thử lại.");
    storageSet(CONSENT_KEY(smeId), record.consent_token);
    return record;
  },
  listConsents: (smeId: string) =>
    request<ConsentRecordOut[]>(`/api/v1/consent/${smeId}`),
  consentStatus: (smeId: string) =>
    request<ConsentStatus>(`/api/v1/consent/${smeId}/status`),
  revokeConsent: (smeId: string, consentId: string) =>
    request(`/api/v1/consent/${smeId}/${consentId}/revoke`, { method: "POST", body: JSON.stringify({}) }),
  revokeCaseConsents: async (smeId: string) => {
    // The serving instance records the revocation and this tab drops its token.
    try {
      return await request<{ revoked_count: number }>(`/api/v1/consent/${smeId}/revoke`, { method: "POST" });
    } finally {
      forgetConsent(smeId);
    }
  },
  forecast: (smeId: string) =>
    request<CashflowForecast>(`/api/v1/cashflow/forecast/${smeId}`),
  analyze: (smeId: string, plan?: NonCreditPlan | null) => plan
    ? request<Analysis>(`/api/v1/cashflow/evaluate/${smeId}`, {
        method: "POST", body: JSON.stringify(plan),
      })
    : request<Analysis>(`/api/v1/cashflow/analyze/${smeId}`),
  diagnosis: (smeId: string) => request<DiagnosisReport>(`/api/v1/diagnosis/${smeId}`),
  optimize: (smeId: string, levers: unknown[]) =>
    request<OptimizeResponse>(`/api/v1/diagnosis/${smeId}/optimize`, {
      method: "POST",
      body: JSON.stringify({ levers }),
    }),
  stressTest: (smeId: string, invoiceId: string, delayDays: number, plan?: NonCreditPlan | null) =>
    request<StressResult>(`/api/v1/stress-test/${smeId}`, {
      method: "POST",
      body: JSON.stringify({ invoice_id: invoiceId, delay_days: delayDays, non_credit: plan }),
    }),
  stressPresets: (smeId: string, invoiceId?: string, plan?: NonCreditPlan | null) =>
    request<StressPresetResult>(
      `/api/v1/stress-test/${smeId}/presets${invoiceId ? `?invoice_id=${encodeURIComponent(invoiceId)}` : ""}`,
      { method: "POST", body: plan ? JSON.stringify(plan) : undefined },
    ),
  advisoryStatus: () => request<{ llm_configured: boolean }>("/api/v1/advisory/status"),
  advisoryCacheMetrics: (signal: AbortSignal) =>
    request<AdvisoryCacheDashboard>("/api/v1/advisory/cache-metrics", { cache: "no-store", signal }),
  chat: (smeId: string, message: string, context?: AdvisoryScenarioContext, plan?: NonCreditPlan | null) =>
    request<ChatResponse>(`/api/v1/advisory/${smeId}/chat`, {
      method: "POST",
      body: JSON.stringify({ message, context, non_credit: plan }),
    }),
  suggestedScenarios: (smeId: string) =>
    request<SuggestedScenario[]>(`/api/v1/advisory/${smeId}/suggested-scenarios`),
  advisoryTraces: (smeId: string, limit = 10) =>
    request<ScenarioTrace[]>(`/api/v1/advisory/${smeId}/traces?limit=${limit}`),
  creditFile: (smeId: string, product: string) =>
    request<CreditFile>(`/api/v1/credit-file/${smeId}/${product}`),
  createSession: (smeId: string, actor: string, scenario?: { invoice_id: string; delay_days: number } | null, plan?: NonCreditPlan | null) =>
    request<ReviewSession>("/api/v1/review/sessions", {
      method: "POST",
      body: JSON.stringify({ sme_id: smeId, created_by: actor, non_credit: plan, ...(scenario && { invoice_id: scenario.invoice_id, delay_days: scenario.delay_days }) }),
    }),
  listSessions: async (smeId: string) => {
    const query = `sme_id=${encodeURIComponent(smeId)}`;
    const sessions = await request<ReviewSession[]>(`/api/v1/review/sessions?${query}`);
    const byId = new Map(sessions.map((session) => [session.session_id, session]));
    const missing = Object.entries(readReviewStates()).filter(([id, item]) => item.sme === smeId && !byId.has(id));
    for (let index = 0; index < missing.length; index += 4) {
      const restored = await Promise.allSettled(missing.slice(index, index + 4).map(([id]) =>
        request<ReviewSession>(`/api/v1/review/sessions/${encodeURIComponent(id)}?${query}`)));
      restored.forEach((item) => { if (item.status === "fulfilled") byId.set(item.value.session_id, item.value); });
    }
    return [...byId.values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
  },
  getSession: (sessionId: string, smeId?: string) =>
    request<ReviewSession>(
      `/api/v1/review/sessions/${sessionId}${smeId ? `?sme_id=${encodeURIComponent(smeId)}` : ""}`,
    ),
  act: (sessionId: string, action: string, actor: string, reason = "", smeId?: string, revision?: number) =>
    request<ReviewSession>(
      `/api/v1/review/sessions/${sessionId}/${action}${
        smeId ? `?sme_id=${encodeURIComponent(smeId)}` : ""
      }`,
      {
        method: "POST",
        body: JSON.stringify({ actor, reason, revision_no: revision }),
      },
    ),
  approveSession: (sessionId: string, smeId: string, actor: string, revision: number, confirmations: ReviewConfirmations) =>
    request<ReviewSession>(`/api/v1/review/sessions/${sessionId}/approve?sme_id=${encodeURIComponent(smeId)}`, {
      method: "POST",
      body: JSON.stringify({ actor, revision_no: revision, confirmations }),
    }),
  editSession: (
    sessionId: string,
    actor: string,
    note: string,
    amountVnd: number | null,
    maSanPham: string | null,
    smeId?: string,
  ) =>
    request<ReviewSession>(
      `/api/v1/review/sessions/${sessionId}/edit${
        smeId ? `?sme_id=${encodeURIComponent(smeId)}` : ""
      }`,
      {
        method: "POST",
        body: JSON.stringify({
          actor,
          note,
          amount_vnd: amountVnd,
          ma_san_pham: maSanPham,
        }),
      },
    ),
  changeScenario: (
    sessionId: string,
    actor: string,
    invoiceId: string | null,
    delayDays: number | null,
    reason: string,
    smeId?: string,
  ) =>
    request<ReviewSession>(
      `/api/v1/review/sessions/${sessionId}/scenario${
        smeId ? `?sme_id=${encodeURIComponent(smeId)}` : ""
      }`,
      {
        method: "POST",
        body: JSON.stringify({
          actor,
          invoice_id: invoiceId,
          delay_days: delayDays,
          reason,
        }),
      },
    ),
  getCustomerAdvisory: (sessionId: string, smeId?: string, revision: "current" | "published" = "current", revisionNo?: number) => {
    const params = new URLSearchParams();
    if (smeId) params.set("sme_id", smeId);
    if (revision === "published") params.set("revision", "published");
    if (revisionNo !== undefined) params.set("revision_no", String(revisionNo));
    const query = params.toString();
    return request<CustomerAdvisory>(
      `/api/v1/review/sessions/${sessionId}/customer-advisory${query ? `?${query}` : ""}`,
    );
  },
};

export function fmtVnd(value: number | null | undefined, precision = 3): string {
  if (value === null || value === undefined) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000) {
    return (value / 1_000_000_000).toLocaleString("vi-VN", { maximumFractionDigits: precision }) + " tỷ";
  }
  if (abs >= 1_000_000) {
    return (value / 1_000_000).toLocaleString("vi-VN", { maximumFractionDigits: 1 }) + " triệu";
  }
  return `${value.toLocaleString("vi-VN")} đ`;
}

/** Ratio as a Vietnamese percentage: 0.1036 -> "10,36%", 1 -> "100%". */
export function fmtPct(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "—";
  return `${(ratio * 100).toLocaleString("vi-VN", { minimumFractionDigits: 0, maximumFractionDigits: digits })}%`;
}

/** Full-precision VND amount, used in tooltips next to the compact fmtVnd value. */
export function fmtVndFull(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value).toLocaleString("vi-VN")} ₫`;
}

/** ISO date (YYYY-MM-DD) -> dd/mm/yyyy; full timestamps are converted to local time. */
export function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(value);
  if (!m) return value;
  if (m[4]) {
    const d = new Date(value);
    if (!Number.isNaN(d.getTime())) {
      const p = (n: number) => String(n).padStart(2, "0");
      return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
    }
    return `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}`;
  }
  return `${m[3]}/${m[2]}/${m[1]}`;
}
