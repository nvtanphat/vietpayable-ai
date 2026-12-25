import React, { useEffect, useState } from "react";
import { AuthSession, InvoiceRow, fetchInvoices, loginUser } from "./api";
import { InboxScreen } from "./features/inbox/InboxScreen";
import { ReviewScreen } from "./features/review/ReviewScreen";

export function App() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [rows, setRows] = useState<InvoiceRow[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  async function refresh(active: AuthSession) {
    const data = await fetchInvoices(active.access_token);
    setRows(data);
  }

  useEffect(() => {
    if (session) refresh(session).catch(() => setRows([]));
  }, [session]);

  async function handleLogin(ev: React.FormEvent) {
    ev.preventDefault();
    setLoginError(null);
    try {
      const s = await loginUser(username, password);
      setSession(s);
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Sign-in failed");
    }
  }

  if (!session) {
    return (
      <div className="panel login-box">
        <h1>VietPayable AI</h1>
        <p>Sign in with your reviewer or approver account.</p>
        {loginError && <div className="notice notice-err">{loginError}</div>}
        <form className="stack" onSubmit={handleLogin}>
          <div className="field-item">
            <label htmlFor="u">Username</label>
            <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} required />
          </div>
          <div className="field-item">
            <label htmlFor="p">Password</label>
            <input id="p" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          <button className="btn btn-primary" type="submit">Sign in</button>
        </form>
      </div>
    );
  }

  return (
    <div>
      <header className="shell-header">
        <div className="brand">
          <span>VietPayable AI</span>
          <span className="brand-sub">Accounts Payable Automation</span>
        </div>
        <nav className="nav-tabs">
          <button className={`nav-btn ${selectedId === null ? "active" : ""}`} onClick={() => setSelectedId(null)}>
            Invoice Inbox
          </button>
          {selectedId !== null && (
            <button className="nav-btn active">Review Workspace</button>
          )}
        </nav>
        <div className="user-meta">
          <span>{session.username} ({session.role})</span>
          <button className="nav-btn" onClick={() => { setSession(null); setSelectedId(null); }}>Sign out</button>
        </div>
      </header>
      <main className="main-wrap">
        {selectedId === null ? (
          <InboxScreen token={session.access_token} rows={rows} onOpen={setSelectedId} onRefresh={() => refresh(session)} />
        ) : (
          <ReviewScreen session={session} invoiceId={selectedId} onBack={() => { setSelectedId(null); refresh(session); }} />
        )}
      </main>
    </div>
  );
}
