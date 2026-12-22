import { FormEvent, useState } from "react";
import { api, WorkspaceIdentity } from "../api";
import { ErrorNotice } from "../components/ui";

export default function WorkspaceLogin({ onSignIn, signingOut, logoutFailed }: {
  onSignIn: (identity: WorkspaceIdentity) => void;
  signingOut: boolean;
  logoutFailed: boolean;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy || signingOut) return;
    setError(null);
    setBusy(true);
    try { onSignIn(await api.login(username.trim(), password)); }
    catch (failure) { setError(failure); }
    finally { setBusy(false); setPassword(""); }
  };
  return <main className="sign-in-shell">
    <form className="card sign-in-card" onSubmit={submit} aria-busy={busy || signingOut}>
      <div className="workspace-logo"><img src="/iuus-logo.png" alt="IuuS" /></div>
      <h1>Đăng nhập IuuS</h1>
      <p className="muted">Mở danh mục hồ sơ được phân công.</p>
      {signingOut && <p className="muted" role="status">Đang kết thúc phiên…</p>}
      {logoutFailed && <p className="muted" role="status">Đã thoát trên thiết bị này. Máy chủ chưa xác nhận kết thúc phiên.</p>}
      <label>Tên tài khoản<input value={username} onChange={(event) => setUsername(event.target.value)} required autoComplete="username" maxLength={64} disabled={busy || signingOut} /></label>
      <label>Mật khẩu<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required autoComplete="current-password" maxLength={128} disabled={busy || signingOut} /></label>
      {error !== null && <ErrorNotice error={error} />}
      <button disabled={busy || signingOut}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>
    </form>
  </main>;
}
