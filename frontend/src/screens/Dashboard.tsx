import { FormEvent, useEffect, useState } from "react";
import { ArrowDownRight, ArrowRight, Building2, Database, Search, ShieldCheck, ShieldOff } from "lucide-react";
import { fmtDate } from "../api";
import { ErrorNotice, Notice, Spinner } from "../components/ui";
import { DEMO_PROFILES } from "../workspace";

interface Health {
  status?: string;
  as_of_date?: string;
  db_filename?: string;
  missing_tables?: string[];
  table_counts?: Record<string, number>;
}

const CONSENT_SCOPES = [
  { code: "cic", label: "CIC", hint: "Lịch sử tín dụng" },
  { code: "core_banking", label: "Core Banking", hint: "Tài khoản, sao kê" },
  { code: "e_invoice", label: "Hóa đơn điện tử", hint: "Hóa đơn đầu ra / đầu vào" },
] as const;

export default function Dashboard({ smeId, consented, revoked, revoking, scope, error: consentError, onOpen, onRevoke }: {
  smeId: string;
  consented: boolean;
  revoked: boolean;
  revoking: boolean;
  scope?: string;
  error: unknown;
  onOpen: (id: string) => void;
  onRevoke: () => void;
}) {
  const consentState = consented ? "granted" : revoked ? "revoked" : "missing";
  const consentLabel = { granted: "Đã cấp (granted)", revoked: "Đã thu hồi (revoked)", missing: "Chưa có (missing)" }[consentState];
  const consentTone = { granted: "ok", revoked: "danger", missing: "warn" }[consentState];
  const [search, setSearch] = useState("");
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [checking, setChecking] = useState(false);

  const checkHealth = async () => {
    setChecking(true);
    setError(null);
    try {
      const response = await fetch("/health");
      setHealth(await response.json() as Health);
    } catch (err) {
      setHealth(null);
      setError(err instanceof SyntaxError ? new TypeError("bad gateway") : err);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => { void checkHealth(); }, []);

  const query = search.trim().toLocaleLowerCase("vi");
  const matches = DEMO_PROFILES.filter((profile) =>
    [profile.name, profile.id, profile.scope, profile.type].some((value) => value.toLocaleLowerCase("vi").includes(query)),
  );
  const isSmeCode = /^sme\d+$/i.test(query);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (isSmeCode) onOpen(query);
    else if (matches.length === 1) onOpen(matches[0].id);
  };

  return (
    <section className="screen customer-workspace">
      <div className="customer-hero">
        <div className="hero-copy">
          <div className="hero-kicker"><span /> TRỢ LÝ RM</div>
          <h1>Tư vấn vốn<br />lưu động.</h1>
          <p>Xem dòng tiền, so sánh phương án và kiểm tra nguồn trả nợ trước khi tư vấn.</p>
          <button type="button" className="hero-button" onClick={() => onOpen(smeId)}>Mở hồ sơ {smeId} <ArrowRight size={17} /></button>
        </div>
        <div className="hero-visual" aria-hidden="true">
          <span className="hero-ring outer" /><span className="hero-ring inner" />
          <span className="hero-graphic-main"><Building2 size={45} strokeWidth={1.25} /></span>
          <span className="hero-graphic-top"><ShieldCheck size={22} strokeWidth={1.7} /></span>
          <span className="hero-graphic-bottom"><ArrowDownRight size={23} strokeWidth={1.7} /></span>
        </div>
      </div>

      <div className="card consent-card" aria-label="Trạng thái consent">
        <div className="card-head">
          <div>
            <h3>Consent và phạm vi · {smeId}</h3>
            <p className="muted">Chưa có consent hợp lệ thì mọi bước phân tích bị chặn (CONSENT_REQUIRED). Thu hồi consent sẽ đóng cổng ngay.</p>
          </div>
          <span className={"badge lg " + consentTone}>{consentLabel}</span>
        </div>
        <div className="consent-badges">
          {CONSENT_SCOPES.map((item) => (
            <span key={item.code} className={"badge " + (consented ? "ok" : "neutral")} title={item.hint}>
              <ShieldCheck size={13} /> {item.code} · {item.label}
            </span>
          ))}
          <span className="badge info" title="Phạm vi tư vấn khóa theo hồ sơ">Phạm vi tư vấn: {scope ?? "chưa xác minh"}</span>
        </div>
        <p className="rm-hint">Consent doanh nghiệp là văn bản ủy quyền pháp lý (TT39/2016, NĐ13/2023). MVP chỉ hiển thị trạng thái, chưa dựng workflow ký.</p>
        {consentError !== null && <ErrorNotice error={consentError} />}
        <div className="actions">
          <button type="button" onClick={() => onOpen(smeId)} disabled={revoking}>{consented ? "Xem quyền truy cập" : "Cấp consent"}</button>
          <button type="button" className="btn-danger" onClick={onRevoke} disabled={!consented || revoking}>
            {revoking ? <Spinner label="Đang thu hồi" /> : <><ShieldOff size={15} /> Thu hồi consent</>}
          </button>
        </div>
      </div>

      <div className="card customer-directory">
        <div className="directory-heading">
          <div><h2>Hồ sơ khách hàng</h2><p className="muted">Chọn một tình huống demo hoặc nhập mã hồ sơ.</p></div>
          <form className="customer-search" onSubmit={submit}>
            <Search size={16} aria-hidden="true" />
            <input aria-label="Tìm hồ sơ SME" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Tìm theo mã hoặc tình huống…" />
            {query && (isSmeCode || matches.length === 1) && <button type="submit" className="btn-secondary btn-sm">Mở hồ sơ</button>}
          </form>
        </div>
        <div className="table-wrap">
          <table className="table directory-table">
            <thead><tr><th>Hồ sơ demo</th><th>Phạm vi</th><th>Ủy quyền</th><th><span className="visually-hidden">Thao tác</span></th></tr></thead>
            <tbody>
              {matches.map((profile) => (
                <tr key={profile.id}>
                  <td><div className="profile-cell">
                    <span aria-hidden="true" className={"profile-initials " + profile.color}>{profile.initials}</span>
                    <div><strong>{profile.name}</strong><span>{profile.id} · {profile.type}</span>
                      <span className="profile-mobile-meta">{profile.scope} · {profile.id === smeId && consented ? "Đã ghi nhận" : "Cần xác nhận"}</span>
                    </div>
                  </div></td>
                  <td><span className="scope-token">{profile.scope}</span></td>
                  <td><span className={profile.id === smeId && consented ? "case-state recorded" : "case-state"}>
                    {profile.id === smeId && consented ? "Đã ghi nhận" : "Cần xác nhận"}
                  </span></td>
                  <td><button type="button" className="icon-button btn-secondary" onClick={() => onOpen(profile.id)} aria-label={"Mở hồ sơ " + profile.id}>
                    <ArrowRight size={17} />
                  </button></td>
                </tr>
              ))}
              {matches.length === 0 && <tr><td colSpan={4} className="directory-empty">
                {isSmeCode ? "Nhấn Mở hồ sơ để kiểm tra mã đã nhập." : "Không có hồ sơ demo khớp. Bạn có thể nhập mã SME để mở trực tiếp."}
              </td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      <div className="dataset-strip card">
        <span className="dataset-icon"><Database size={18} /></span>
        <div><strong>{health?.status === "ok" ? "Nguồn dữ liệu sẵn sàng" : "Kết nối dữ liệu BTC"}</strong>
          <p className="muted">{health ? "Ngày đánh giá " + fmtDate(health.as_of_date) + " · " + (health.db_filename ?? "SQLite") : "Kiểm tra kết nối trước khi phân tích."}</p>
        </div>
        <button type="button" className="btn-secondary btn-sm" onClick={() => void checkHealth()} disabled={checking}>
          {checking ? <Spinner label="Đang kiểm tra" /> : "Kiểm tra lại"}
        </button>
      </div>
      {error !== null && <ErrorNotice error={error} />}
      {!!health?.missing_tables?.length && <Notice tone="warn" title="Thiếu bảng dữ liệu">{health.missing_tables.join(", ")}</Notice>}
    </section>
  );
}
