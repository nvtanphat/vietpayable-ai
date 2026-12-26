import React, { useEffect, useState } from "react";
import {
  AuthSession,
  InvoiceDetail,
  approveInvoice,
  createErpDraft,
  downloadExport,
  fetchInvoiceDetail,
  rejectInvoice,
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

function evPillClass(status: string | undefined): string {
  if (status === "verified_spatial" || status === "verified_xml") return "pill pill-ok";
  if (status === "unverified") return "pill pill-err";
  return "pill pill-neutral";
}

export function ReviewScreen({ session, invoiceId, onBack }: Props) {
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("Verified against source document");
  const [showReject, setShowReject] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [xmlText, setXmlText] = useState<string | null>(null);
  const [pageNum, setPageNum] = useState(1);
  const [imgSize, setImgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [activeField, setActiveField] = useState<string | null>(null);

  async function loadPage(route: string, page: number) {
    const isXml = route === "xml";
    const endpoint = isXml ? `/api/invoices/${invoiceId}/file` : `/api/invoices/${invoiceId}/page-image?page=${page}`;
    const resp = await fetch(endpoint, { headers: { Authorization: `Bearer ${session.access_token}` } });
    if (!resp.ok) return;
    if (isXml) {
      setXmlText(await resp.text());
      setPreviewUrl(null);
      return;
    }
    const blob = await resp.blob();
    setXmlText(null);
    setPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return URL.createObjectURL(blob);
    });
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

  if (!detail) return <div className="notice">{msg?.text ?? "Loading invoice..."}</div>;

  const inv = detail.invoice;
  const evJson = inv.evidence_json ?? {};
  const origJson = inv.original_extracted_json ?? {};
  const lineItems = inv.extracted_json?.line_items ?? [];
  const matchLines = inv.match_json?.lines ?? [];
  const locked = inv.status === "draft_created";

  // Prefer independent OCR/PDF evidence boxes from evidence_json; fall back to extracted_json spans.
  const evidenceBoxes = EDIT_FIELDS.map((f) => {
    const ind = evJson[f.key];
    const extNode = (inv.extracted_json ?? {})[f.key] as { evidence?: { page?: number | null; polygon?: number[][] | null } } | undefined;
    const poly = ind?.polygon ?? extNode?.evidence?.polygon;
    const pno = ind?.page ?? extNode?.evidence?.page ?? 1;
    if (!poly || poly.length !== 4 || pno !== pageNum) return null;
    const xs = poly.map((p) => Number(p[0]));
    const ys = poly.map((p) => Number(p[1]));
    const scale = inv.route === "digital_pdf" ? 1.6 : 1.0;
    return { key: f.key, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale };
  }).filter((b): b is { key: string; x: number; y: number; w: number; h: number } => b !== null);

  async function runAction(fn: () => Promise<string | void>, okText: string) {
    setBusy(true);
    setMsg(null);
    try {
      const custom = await fn();
      await load();
      setMsg({ kind: "ok", text: custom || okText });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Action failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="toolbar">
        <div>
          <button className="btn" onClick={onBack} style={{ marginBottom: 8 }}>Back to Workspace</button>
          <h1 className="page-title">Invoice Review: {inv.document_id}</h1>
          <p className="page-hint">
            Status: <strong>{inv.status}</strong> | Version: v{inv.version} | Route: {inv.route} | Match: <strong>{inv.match_status}</strong>
            {inv.reliability_score != null ? ` | Reliability (${inv.reliability_kind ?? "heuristic"}): ${(inv.reliability_score * 100).toFixed(1)}%` : ""}
            {inv.erp_draft_id ? ` | ERP Draft: ${inv.erp_draft_id}` : ""}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button className="btn" onClick={() => downloadExport(session.access_token, inv.id, "json", inv.document_id)}>Export JSON</button>
          <button className="btn" onClick={() => downloadExport(session.access_token, inv.id, "xlsx", inv.document_id)}>Export Excel</button>
          {session.role === "approver" && (
            <>
              <button className="btn btn-danger" disabled={busy || locked} onClick={() => setShowReject((v) => !v)}>Reject</button>
              <button className="btn btn-approve" disabled={busy || locked || inv.status === "approved"} onClick={() => void runAction(() => approveInvoice(session.access_token, inv.id, inv.version), "Invoice approved.")}>
                Approve invoice
              </button>
              <button className="btn btn-primary" disabled={busy || inv.status !== "approved"} onClick={() => void runAction(async () => { const r = await createErpDraft(session.access_token, inv.id); return `ERPNext Draft created: ${r.erp_draft_id}`; }, "ERPNext Draft verified.")}>
                Create ERPNext Draft
              </button>
            </>
          )}
        </div>
      </div>

      {showReject && !locked && (
        <div className="panel" style={{ marginBottom: 14 }}>
          <div className="reject-bar">
            <label htmlFor="rej-reason" style={{ fontWeight: 600, color: "#b91c1c" }}>Rejection reason:</label>
            <input id="rej-reason" value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Explain why this invoice is rejected..." />
            <button
              className="btn btn-danger"
              disabled={busy || rejectReason.trim().length < 3}
              onClick={() => void runAction(async () => { await rejectInvoice(session.access_token, inv.id, inv.version, rejectReason.trim()); setShowReject(false); }, "Invoice rejected.")}
            >
              Confirm reject
            </button>
          </div>
        </div>
      )}

      {msg && <div className={`notice ${msg.kind === "err" ? "notice-err" : "notice-ok"}`}>{msg.text}</div>}

      <div className="split-workspace">
        <div className="panel sticky-panel">
          <div className="panel-head">
            <h2>Source Document &amp; Exceptions</h2>
            {(inv.page_count ?? 1) > 1 && (
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <button className="btn" disabled={pageNum <= 1} onClick={() => { const p = pageNum - 1; setPageNum(p); void loadPage(inv.route, p); }}>Prev</button>
                <span style={{ fontSize: 12, color: "#4b5c71" }}>Page {pageNum} / {inv.page_count}</span>
                <button className="btn" disabled={pageNum >= (inv.page_count ?? 1)} onClick={() => { const p = pageNum + 1; setPageNum(p); void loadPage(inv.route, p); }}>Next</button>
              </div>
            )}
          </div>
          <div style={{ padding: 12, borderBottom: "1px solid #edf2f7" }}>
            <div className="reason-wrap">
              {(inv.reason_codes ?? []).length === 0 ? <span className="pill pill-ok">NO_EXCEPTIONS</span> : inv.reason_codes.map((c) => <span key={c} className="pill pill-warn">{c}</span>)}
            </div>
          </div>
          {xmlText !== null ? (
            <pre className="xml-pre">{xmlText}</pre>
          ) : previewUrl ? (
            <div style={{ position: "relative" }}>
              <img src={previewUrl} alt={inv.filename} onLoad={(e) => setImgSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} style={{ width: "100%", height: "auto", display: "block" }} />
              {imgSize.w > 0 && evidenceBoxes.length > 0 && (
                <svg viewBox={`0 0 ${imgSize.w} ${imgSize.h}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}>
                  {evidenceBoxes.map((b) => (
                    <rect key={b.key} x={b.x} y={b.y} width={Math.max(4, b.w)} height={Math.max(4, b.h)} fill={activeField === b.key ? "rgba(29, 78, 216, 0.25)" : "rgba(4, 120, 87, 0.14)"} stroke={activeField === b.key ? "#1d4ed8" : "#047857"} strokeWidth={activeField === b.key ? 3 : 2} />
                  ))}
                </svg>
              )}
            </div>
          ) : (
            <div style={{ padding: 24, color: "#4b5c71" }}>Loading authenticated document preview...</div>
          )}
        </div>

        <div className="stack">
          <div className="panel">
            <div className="panel-head">
              <h2>Extracted Fields &amp; Independent Evidence</h2>
              <button className="btn btn-primary" disabled={busy || locked} onClick={() => void runAction(() => saveCorrections(session.access_token, inv.id, inv.version, reason, draft), "Saved corrections and recorded audit event.")}>
                Save corrections
              </button>
            </div>
            <div className="field-grid">
              {EDIT_FIELDS.map((f) => {
                const ev = evJson[f.key];
                const origVal = origJson[f.key]?.normalized;
                const origStr = origVal == null ? "" : String(origVal);
                const changed = origStr !== "" && origStr !== (draft[f.key] ?? "");
                return (
                  <div className="field-item" key={f.key}>
                    <div className="field-label-row">
                      <label htmlFor={`fld-${f.key}`}>{f.label}</label>
                      {ev && <span className={evPillClass(ev.status)} title={ev.xml_path ?? ev.reason}>{ev.status}</span>}
                    </div>
                    <input
                      id={`fld-${f.key}`}
                      disabled={locked}
                      value={draft[f.key] ?? ""}
                      onFocus={() => setActiveField(f.key)}
                      onBlur={() => setActiveField(null)}
                      onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                    />
                    {changed && <div className="orig-hint">Original AI: {origStr}</div>}
                  </div>
                );
              })}
              <div className="field-item" style={{ gridColumn: "1 / -1" }}>
                <label htmlFor="fld-reason">Audit reason for edits</label>
                <input id="fld-reason" disabled={locked} value={reason} onChange={(e) => setReason(e.target.value)} />
              </div>
            </div>
          </div>

          <div className="panel">
            <div className="panel-head">
              <h2>PO / Goods Receipt Matching</h2>
              <span className={evPillClass(inv.match_status === "matched" || inv.match_status === "partial_receipt_ok" ? "verified_xml" : inv.match_status === "exception" ? "unverified" : undefined)}>
                {inv.match_status}
              </span>
            </div>
            <div className="table-scroll">
              <table className="ledger-table">
                <thead>
                  <tr><th>Line</th><th>SKU</th><th className="num">Eligible Qty</th><th className="num">Billed Qty</th><th className="num">Qty Var</th><th className="num">Price Var</th><th>Codes</th></tr>
                </thead>
                <tbody>
                  {matchLines.length === 0 ? (
                    <tr><td colSpan={7} style={{ textAlign: "center", color: "#4b5c71", padding: 14 }}>No PO/GR matching rows recorded for this invoice.</td></tr>
                  ) : matchLines.map((ml, i) => (
                    <tr key={i}>
                      <td>{ml.invoice_line_id}</td>
                      <td>{ml.matched_sku ?? "—"}</td>
                      <td className="num">{ml.eligible_qty}</td>
                      <td className="num">{ml.billed_qty}</td>
                      <td className="num">{ml.qty_variance}</td>
                      <td className="num">{ml.price_variance}</td>
                      <td><div className="reason-wrap">{ml.reason_codes.map((c) => <span key={c} className="pill pill-neutral">{c}</span>)}</div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel">
            <div className="panel-head"><h2>Line Items ({lineItems.length})</h2></div>
            <div className="table-scroll">
              <table className="ledger-table">
                <thead>
                  <tr><th>SKU</th><th>Description</th><th>UOM</th><th className="num">Qty</th><th className="num">Unit Price</th><th className="num">Amount</th><th className="num">VAT</th></tr>
                </thead>
                <tbody>
                  {lineItems.length === 0 ? (
                    <tr><td colSpan={7} style={{ textAlign: "center", color: "#4b5c71", padding: 18 }}>No extracted line items.</td></tr>
                  ) : lineItems.map((ln, idx) => (
                    <tr key={idx}>
                      <td>{String(ln.sku?.normalized ?? "—")}</td>
                      <td>{String(ln.description?.normalized ?? "—")}</td>
                      <td>{String(ln.uom?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.quantity?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.unit_price?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.line_amount?.normalized ?? "—")}</td>
                      <td className="num">{String(ln.vat_rate?.normalized ?? "—")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel">
            <div className="panel-head"><h2>Audit History ({detail.audit_events.length})</h2></div>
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
