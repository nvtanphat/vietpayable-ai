import React, { useEffect, useState } from "react";
import {
  AuthSession,
  InvoiceDetail,
  approveInvoice,
  createErpDraft,
  downloadExport,
  fetchInvoiceDetail,
  saveCorrections,
} from "../../api";

interface Props {
  session: AuthSession;
  invoiceId: number;
  onBack: () => void;
}

const EDIT_FIELDS: Array<{ key: string; label: string }> = [
  { key: "invoice_series", label: "Series" },
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date" },
  { key: "po_reference", label: "PO reference" },
  { key: "seller_tax_id", label: "Seller tax ID" },
  { key: "seller_name", label: "Seller name" },
  { key: "subtotal_amount", label: "Subtotal" },
  { key: "total_tax_amount", label: "VAT total" },
  { key: "total_amount", label: "Grand total" },
];

export function ReviewScreen({ session, invoiceId, onBack }: Props) {
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("Verified against source document");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewKind, setPreviewKind] = useState<"image" | "text">("text");
  const [pageNum, setPageNum] = useState(1);
  const [imgSize, setImgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [activeField, setActiveField] = useState<string | null>(null);

  async function loadPage(route: string, page: number) {
    const isXml = route === "xml";
    const endpoint = isXml ? `/api/invoices/${invoiceId}/file` : `/api/invoices/${invoiceId}/page-image?page=${page}`;
    setPreviewKind(isXml ? "text" : "image");
    const resp = await fetch(endpoint, { headers: { Authorization: `Bearer ${session.access_token}` } });
    if (resp.ok) {
      const blob = await resp.blob();
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return URL.createObjectURL(blob);
      });
    }
  }

  async function load(targetPage = pageNum) {
    const data = await fetchInvoiceDetail(session.access_token, invoiceId);
    setDetail(data);
    const next: Record<string, string> = {};
    for (const f of EDIT_FIELDS) {
      const val = (data.invoice as unknown as Record<string, unknown>)[f.key];
      next[f.key] = val == null ? "" : String(val);
    }
    setDraft(next);
    await loadPage(data.invoice.route, targetPage);
  }

  useEffect(() => {
    load().catch((e) => setMsg({ kind: "err", text: String(e) }));
    return () => {
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [invoiceId]);

  if (!detail) {
    return <div className="notice">{msg?.text ?? "Loading invoice..."}</div>;
  }

  const inv = detail.invoice;
  const lineItems = inv.extracted_json?.line_items ?? [];
  const evidenceBoxes = EDIT_FIELDS.map((f) => {
    const node = (inv.extracted_json ?? {})[f.key] as { evidence?: { page?: number | null; polygon?: number[][] | null } } | undefined;
    const poly = node?.evidence?.polygon;
    if (!poly || poly.length !== 4 || (node?.evidence?.page ?? 1) !== pageNum) return null;
    const xs = poly.map((p) => Number(p[0]));
    const ys = poly.map((p) => Number(p[1]));
    return { key: f.key, x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) };
  }).filter((b): b is { key: string; x: number; y: number; w: number; h: number } => b !== null);

  async function handleSave() {
    setBusy(true);
    setMsg(null);
    try {
      await saveCorrections(session.access_token, inv.id, inv.version, reason, draft);
      await load();
      setMsg({ kind: "ok", text: "Saved user corrections and recorded audit event." });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Save failed" });
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove() {
    setBusy(true);
    setMsg(null);
    try {
      await approveInvoice(session.access_token, inv.id, inv.version);
      await load();
      setMsg({ kind: "ok", text: "Invoice approved." });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Approval failed" });
    } finally {
      setBusy(false);
    }
  }

  async function handleErpDraft() {
    setBusy(true);
    setMsg(null);
    try {
      const res = await createErpDraft(session.access_token, inv.id);
      await load();
      setMsg({ kind: "ok", text: `ERPNext Draft created: ${res.erp_draft_id}` });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "ERPNext draft failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="toolbar">
        <div>
          <button className="btn" onClick={onBack} style={{ marginBottom: 8 }}>Back to Inbox</button>
          <h1 className="page-title">Review Workspace: {inv.document_id}</h1>
          <p className="page-hint">
            Status: <strong>{inv.status}</strong> · Version: v{inv.version} · Route: {inv.route}
            {inv.calibration_prob != null ? ` · Confidence: ${(inv.calibration_prob * 100).toFixed(1)}%` : ""}
            {inv.erp_draft_id ? ` · ERP Draft: ${inv.erp_draft_id}` : ""}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn" onClick={() => downloadExport(session.access_token, inv.id, "json", inv.document_id)}>Export JSON</button>
          <button className="btn" onClick={() => downloadExport(session.access_token, inv.id, "xlsx", inv.document_id)}>Export Excel</button>
          {session.role === "approver" && (
            <>
              <button className="btn btn-approve" disabled={busy || inv.status === "approved" || inv.status === "draft_created"} onClick={handleApprove}>
                Approve invoice
              </button>
              <button className="btn btn-primary" disabled={busy || inv.status !== "approved"} onClick={handleErpDraft}>
                Create ERPNext Draft
              </button>
            </>
          )}
        </div>
      </div>

      {msg && <div className={`notice ${msg.kind === "err" ? "notice-err" : "notice-ok"}`}>{msg.text}</div>}

      <div className="split-workspace">
        <div className="panel">
          <div className="panel-head">
            <h2>Source Document &amp; Exceptions</h2>
            {(inv.page_count ?? 1) > 1 && (
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <button
                  className="btn"
                  disabled={pageNum <= 1}
                  onClick={() => {
                    const p = Math.max(1, pageNum - 1);
                    setPageNum(p);
                    loadPage(inv.route, p);
                  }}
                >
                  Prev
                </button>
                <span style={{ fontSize: 12, color: "#475569" }}>
                  Page {pageNum} / {inv.page_count}
                </span>
                <button
                  className="btn"
                  disabled={pageNum >= (inv.page_count ?? 1)}
                  onClick={() => {
                    const p = Math.min(inv.page_count ?? 1, pageNum + 1);
                    setPageNum(p);
                    loadPage(inv.route, p);
                  }}
                >
                  Next
                </button>
              </div>
            )}
          </div>
          <div style={{ padding: 12, borderBottom: "1px solid #edf2f7" }}>
            <div className="reason-wrap">
              {(inv.reason_codes ?? []).length === 0 ? (
                <span className="pill pill-ok">NO_EXCEPTIONS</span>
              ) : (
                inv.reason_codes.map((c) => <span key={c} className="pill pill-warn">{c}</span>)
              )}
            </div>
          </div>
          {previewUrl ? (
            previewKind === "image" ? (
              <div style={{ position: "relative", borderTop: "1px solid #edf2f7" }}>
                <img
                  src={previewUrl}
                  alt={inv.filename}
                  onLoad={(e) => setImgSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
                  style={{ width: "100%", height: "auto", display: "block" }}
                />
                {imgSize.w > 0 && evidenceBoxes.length > 0 && (
                  <svg
                    viewBox={`0 0 ${(imgSize.w / 1.6).toFixed(1)} ${(imgSize.h / 1.6).toFixed(1)}`}
                    style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}
                  >
                    {evidenceBoxes.map((b) => (
                      <rect
                        key={b.key}
                        x={b.x}
                        y={b.y}
                        width={Math.max(4, b.w)}
                        height={Math.max(4, b.h)}
                        fill={activeField === b.key ? "rgba(37, 99, 235, 0.25)" : "rgba(16, 185, 129, 0.14)"}
                        stroke={activeField === b.key ? "#1d4ed8" : "#059669"}
                        strokeWidth={activeField === b.key ? 2 : 1}
                      />
                    ))}
                  </svg>
                )}
              </div>
            ) : (
              <iframe className="doc-frame" src={previewUrl} title={inv.filename} />
            )
          ) : (
            <div style={{ padding: 24, color: "#64748b" }}>Loading authenticated document preview...</div>
          )}
        </div>

        <div className="stack">
          <div className="panel">
            <div className="panel-head">
              <h2>Extracted &amp; Editable Fields</h2>
              <button className="btn btn-primary" disabled={busy || inv.status === "draft_created"} onClick={handleSave}>Save corrections</button>
            </div>
            <div className="field-grid">
              {EDIT_FIELDS.map((f) => (
                <div className="field-item" key={f.key}>
                  <label htmlFor={`fld-${f.key}`}>{f.label}</label>
                  <input
                    id={`fld-${f.key}`}
                    disabled={inv.status === "draft_created"}
                    value={draft[f.key] ?? ""}
                    onFocus={() => setActiveField(f.key)}
                    onBlur={() => setActiveField(null)}
                    onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                  />
                </div>
              ))}
              <div className="field-item" style={{ gridColumn: "1 / -1" }}>
                <label htmlFor="fld-reason">Audit reason for edits</label>
                <input id="fld-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panel-head"><h2>Line Items ({lineItems.length})</h2></div>
            <table className="ledger-table">
              <thead>
                <tr><th>SKU</th><th>Description</th><th className="num">Qty</th><th className="num">Unit Price</th><th className="num">Amount</th></tr>
              </thead>
              <tbody>
                {lineItems.length === 0 ? (
                  <tr><td colSpan={5} style={{ textAlign: "center", color: "#64748b", padding: 18 }}>No extracted line items.</td></tr>
                ) : (
                  lineItems.map((ln, idx) => (
                    <tr key={idx}>
                      <td>{String(ln.sku?.normalized ?? "—")}</td>
                      <td>{String(ln.description?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.quantity?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.unit_price?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.line_amount?.normalized ?? "—")}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <div className="panel-head"><h2>Audit History</h2></div>
            <ul className="audit-list">
              {detail.audit_events.map((ev) => (
                <li key={ev.id}>
                  <strong>{ev.action}</strong> by {ev.actor} · {ev.created_at}
                  {ev.reason ? ` — ${ev.reason}` : ""}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
