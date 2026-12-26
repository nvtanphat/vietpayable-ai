import React, { useEffect, useRef, useState } from "react";
import { AuthSession, InvoiceQuery, InvoiceRow, fetchInvoices, loginUser, uploadInvoiceFile } from "./api";
import { AuditLogsView } from "./features/audit/AuditLogsView";
import { InboxScreen } from "./features/inbox/InboxScreen";
import { OverviewScreen } from "./features/overview/OverviewScreen";
import { PurchaseOrdersView } from "./features/po/PurchaseOrdersView";
import { ReviewScreen } from "./features/review/ReviewScreen";
import { SuppliersView } from "./features/suppliers/SuppliersView";

type NavView = "overview" | "invoices" | "pos" | "suppliers" | "audit";

export function App() {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [session, setSession] = useState<AuthSession | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [rows, setRows] = useState<InvoiceRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [globalMsg, setGlobalMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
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

  async function handleSidebarUpload(ev: React.ChangeEvent<HTMLInputElement>) {
    if (!session) return;
    const files = Array.from(ev.target.files ?? []);
    if (files.length === 0) return;
    setUploading(true);
    setGlobalMsg(null);
    let ok = 0;
    const errs: string[] = [];
    for (const file of files) {
      try {
        await uploadInvoiceFile(session.access_token, file);
        ok += 1;
      } catch (err) {
        errs.push(`${file.name}: ${err instanceof Error ? err.message : "Tải lên thất bại"}`);
      }
    }
    setGlobalMsg(
      errs.length === 0
        ? { kind: "ok", text: `Đã tải lên ${ok} hóa đơn.` }
        : { kind: "err", text: `${ok > 0 ? `Thành công ${ok}. ` : ""}${errs.join(" | ")}` }
    );
    setView("invoices");
    setSelectedId(null);
    await refresh(session);
    setUploading(false);
    if (fileRef.current) fileRef.current.value = "";
  }

  function openInvoice(id: number) {
    setView("invoices");
    setSelectedId(id);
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
  const navItems: Array<{ key: NavView; label: string; icon: React.ReactNode }> = [
    { key: "overview", label: "Tổng quan", icon: <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z" /></svg> },
    { key: "invoices", label: "Hóa đơn", icon: <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3z" /><path d="M9 8h6M9 12h6" /></svg> },
    { key: "pos", label: "Đơn mua hàng", icon: <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="9" cy="20" r="1.5" /><circle cx="17" cy="20" r="1.5" /><path d="M3 4h2l2.4 11h10.8l2-8H6.5" /></svg> },
    { key: "suppliers", label: "Nhà cung cấp", icon: <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" /></svg> },
    { key: "audit", label: "Nhật ký", icon: <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" /><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" /></svg> },
  ];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M4 4h11l5 5v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z" />
            <path d="M8 10h8M8 14h8M8 18h5" />
          </svg>
          <span>VietPayable</span>
        </div>

        <input ref={fileRef} type="file" multiple accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleSidebarUpload} />
        <button className="side-upload-btn" disabled={uploading} onClick={() => fileRef.current?.click()}>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="17 8 12 3 7 8" /><line x1="12" y1="3" x2="12" y2="15" />
          </svg>
          {uploading ? "Đang tải lên..." : "Tải hóa đơn lên"}
        </button>

        <nav className="sidebar-nav" aria-label="Điều hướng chính">
          {navItems.map((it) => (
            <button key={it.key} className={`side-btn ${view === it.key ? "active" : ""}`} onClick={() => { setView(it.key); setSelectedId(null); setGlobalMsg(null); }}>
              {it.icon}
              {it.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="user-chip">
            <span className="user-avatar">{session.username.slice(0, 1).toUpperCase()}</span>
            <span>{session.username}<span className="user-role">{roleVi}</span></span>
          </div>
          <button className="side-btn" onClick={() => { setSession(null); setSelectedId(null); setQuery({}); setView("invoices"); setGlobalMsg(null); }}>
            Đăng xuất
          </button>
        </div>
      </aside>
      <main className="main-area">
        <div className="main-content">
          {globalMsg && <div className={`notice ${globalMsg.kind === "err" ? "notice-err" : "notice-ok"}`}>{globalMsg.text}</div>}
          {view === "overview" ? (
            <OverviewScreen token={session.access_token} onOpenInvoice={openInvoice} onNavigate={(v) => { setView(v); setSelectedId(null); }} />
          ) : view === "pos" ? (
            <PurchaseOrdersView token={session.access_token} />
          ) : view === "suppliers" ? (
            <SuppliersView token={session.access_token} />
          ) : view === "audit" ? (
            <AuditLogsView token={session.access_token} onOpenInvoice={openInvoice} />
          ) : selectedId === null ? (
            <InboxScreen token={session.access_token} rows={rows} loading={loading} query={query} onQueryChange={setQuery} onOpen={setSelectedId} onRefresh={(ov) => refresh(session, ov)} />
          ) : (
            <ReviewScreen session={session} invoiceId={selectedId} onBack={() => { setSelectedId(null); void refresh(session); }} />
          )}
        </div>
      </main>
    </div>
  );
}
