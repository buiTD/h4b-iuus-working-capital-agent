import { FormEvent, useState } from "react";
import { api, WorkspaceIdentity } from "../api";
import { ErrorNotice } from "../components/ui";

export default function WorkspaceLogin({ onSignIn }: { onSignIn: (identity: WorkspaceIdentity) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try { onSignIn(await api.login(username.trim(), password)); }
    catch (failure) { setError(failure); }
    finally { setBusy(false); setPassword(""); }
  };
  return <main className="sign-in-shell">
    <form className="card sign-in-card" onSubmit={submit}>
      <div className="workspace-logo"><img src="/iuus-logo.png" alt="IuuS" /></div>
      <h1>Đăng nhập IuuS</h1>
      <p className="muted">Mở danh mục hồ sơ được phân công.</p>
      <label>Tên tài khoản<input value={username} onChange={(event) => setUsername(event.target.value)} required autoComplete="username" maxLength={64} /></label>
      <label>Mật khẩu<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required autoComplete="current-password" maxLength={128} /></label>
      {error !== null && <ErrorNotice error={error} />}
      <button disabled={busy}>{busy ? "Đang đăng nhập…" : "Đăng nhập"}</button>
    </form>
  </main>;
}
