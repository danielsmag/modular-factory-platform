import { useEffect, useState, type FormEvent } from "react";
import { appVersion } from "../lib/api";
import { versionLabel } from "../lib/format";
import { signIn } from "../lib/session";

export function Login() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState("");
  useEffect(() => {
    void appVersion().then(setVersion, () => {});
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await signIn(username, password);
      location.reload();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setBusy(false);
    }
  }

  return (
    <main className="signin">
      <form className="card signin-box" onSubmit={submit}>
        <h1>Sign in to mfactory</h1>
        {error && (
          <div className="notice" role="alert">
            {error}
          </div>
        )}
        <label className="conn-field">
          <span className="conn-label">Username</span>
          <input name="username" autoComplete="username" autoFocus required value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="conn-field">
          <span className="conn-label">Password</span>
          <input name="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        {version && <p className="signin-ver">{versionLabel(version)}</p>}
      </form>
    </main>
  );
}
