import React, { useEffect, useState } from "react";
import { AuthSession, InvoiceQuery, InvoiceRow, fetchInvoices, loginUser } from "./api";
import { InboxScreen } from "./features/inbox/InboxScreen";
import { PurchaseOrdersView } from "./features/po/PurchaseOrdersView";
import { ReviewScreen } from "./features/review/ReviewScreen";

type NavView = "invoices" | "pos";

export function App() {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [rows, setRows] = useState<InvoiceRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState<InvoiceQuery>({});
  const [view, setView] = useState<NavView>("invoices");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  async function refresh(active: AuthSession, override?: InvoiceQuery) {
    setLoading(true);
    try {
      setRows(await fetchInvoices(active.access_token, override ?? query));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (session) void refresh(session).catch(() => setRows([]));
  }, [session]);

  async function handleLogin(ev: React.FormEvent) {
    ev.preventDefault();
    setLoginError(null);
    try {
      setSession(await loginUser(username, password));
    } catch (err) {
      setLoginError(err instanceof Error ? err.message : "Đăng nhập thất bại");
    }
  }

  if (!session) {
    return (
      <div className="login-wrap">
        <div className="login-card">
          <div className="login-head">
            <div className="login-brand">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M4 4h11l5 5v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z" />
                <path d="M8 10h8M8 14h8M8 18h5" />
              </svg>
              <h1>VietPayable</h1>
            </div>
            <p>Đăng nhập để rà soát và đối soát hóa đơn phải trả</p>
          </div>
          <form className="login-body" onSubmit={handleLogin}>
            {loginError && <div className="notice notice-err" style={{ marginBottom: 0 }}>{loginError}</div>}
            <div className="form-row">
              <div className="form-label-head"><label htmlFor="u">Tên đăng nhập</label></div>
              <input id="u" value={username} onChange={(e) => setUsername(e.target.value)} required />
            </div>
            <div className="form-row">
              <div className="form-label-head"><label htmlFor="p">Mật khẩu</label></div>
              <input id="p" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </div>
            <button className="btn btn-primary" type="submit" style={{ marginTop: 4 }}>Đăng nhập</button>
          </form>
        </div>
      </div>
    );
  }

  const roleVi = session.role === "approver" ? "Người duyệt" : "Người rà soát";
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M4 4h11l5 5v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z" />
            <path d="M8 10h8M8 14h8M8 18h5" />
          </svg>
          <span>VietPayable</span>
        </div>
        <nav className="sidebar-nav" aria-label="Điều hướng chính">
          <button
            className={`side-btn ${view === "invoices" ? "active" : ""}`}
            onClick={() => { setView("invoices"); setSelectedId(null); }}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3z" /><path d="M9 8h6M9 12h6" />
            </svg>
            Hóa đơn
          </button>
          <button
            className={`side-btn ${view === "pos" ? "active" : ""}`}
            onClick={() => { setView("pos"); setSelectedId(null); }}
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
              <circle cx="9" cy="20" r="1.5" /><circle cx="17" cy="20" r="1.5" />
              <path d="M3 4h2l2.4 11h10.8l2-8H6.5" />
            </svg>
            Đơn mua hàng
          </button>
        </nav>
        <div className="sidebar-foot">
          <div className="user-chip">
            <span className="user-avatar">{session.username.slice(0, 1).toUpperCase()}</span>
            <span>{session.username}<span className="user-role">{roleVi}</span></span>
          </div>
          <button className="side-btn" onClick={() => { setSession(null); setSelectedId(null); setQuery({}); setView("invoices"); }}>
            Đăng xuất
          </button>
        </div>
      </aside>
      <main className="main-area">
        <div className="main-content">
          {view === "pos" ? (
            <PurchaseOrdersView token={session.access_token} />
          ) : selectedId === null ? (
            <InboxScreen
              token={session.access_token}
              rows={rows}
              loading={loading}
              query={query}
              onQueryChange={setQuery}
              onOpen={setSelectedId}
              onRefresh={(ov) => refresh(session, ov)}
            />
          ) : (
            <ReviewScreen session={session} invoiceId={selectedId} onBack={() => { setSelectedId(null); void refresh(session); }} />
          )}
        </div>
      </main>
    </div>
  );
}
