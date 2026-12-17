import { useState, type FormEvent } from "react";

import { ApiError, signIn, type Me } from "../lib/api";

export function SignIn({ onSignedIn }: { onSignedIn: (me: Me) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onSignedIn(await signIn(username, password));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="signin">
      <form className="card card-body signin-card" onSubmit={(e) => void submit(e)}>
        <div className="brand" style={{ marginBottom: 8 }}>
          <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
            <rect x="1" y="1" width="26" height="26" rx="7" fill="var(--text)" />
            <path d="M8 18 L12 12 L16 15 L20 9" stroke="var(--surface)" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="brand-name">IIoT Data Hub</span>
        </div>
        <p className="muted" style={{ fontSize: 13 }}>
          A working prototype of an industrial IoT platform: motors over MQTT, Modbus TCP and OPC UA,
          ML fault prediction, prescriptions, an AI maintenance assistant and vision quality checks.
          All plant data is simulated.
        </p>
        <h1 style={{ fontSize: 20, fontWeight: 650 }}>Sign in</h1>
        <label className="field">
          <span>Username</span>
          <input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required maxLength={64} />
        </label>
        <label className="field">
          <span>Password</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required maxLength={256} />
        </label>
        {error && <p className="banner" role="alert">{error}</p>}
        <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className="faint" style={{ fontSize: 12 }}>Demo users: operator, maintenance, admin. Passwords are in your .env file.</p>
      </form>
    </main>
  );
}
