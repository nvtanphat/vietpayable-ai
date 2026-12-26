import React, { useRef, useState } from "react";
import { InvoiceQuery, InvoiceRow, retryInvoice, uploadInvoiceFile } from "../../api";

interface Props {
  token: string;
  rows: InvoiceRow[];
  loading: boolean;
  query: InvoiceQuery;
  onQueryChange: (next: InvoiceQuery) => void;
  onOpen: (id: number) => void;
  onRefresh: (override?: InvoiceQuery) => Promise<void>;
}

function statusClass(status: string): string {
  if (status === "approved" || status === "draft_created" || status === "ready_for_approval") return "pill pill-ok";
  if (status === "needs_review" || status === "queued") return "pill pill-warn";
  if (status === "failed" || status === "rejected") return "pill pill-err";
  return "pill pill-neutral";
}

function matchClass(status: string): string {
  if (status === "matched" || status === "partial_receipt_ok") return "pill pill-ok";
  if (status === "exception" || status === "po_not_found") return "pill pill-err";
  return "pill pill-neutral";
}

export function InboxScreen({ token, rows, loading, query, onQueryChange, onOpen, onRefresh }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const counts = {
    total: rows.length,
    needsReview: rows.filter((r) => r.status === "needs_review").length,
    ready: rows.filter((r) => r.status === "ready_for_approval").length,
    drafts: rows.filter((r) => r.status === "draft_created").length,
    exceptions: rows.filter((r) => r.status === "rejected" || r.status === "failed" || r.match_status === "exception").length,
  };

  async function handleFileChange(ev: React.ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const created = await uploadInvoiceFile(token, file);
      setMessage({ kind: "ok", text: `Uploaded ${created.document_id} and queued for processing.` });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Upload failed" });
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function handleRetry(id: number) {
    setBusy(true);
    setMessage(null);
    try {
      await retryInvoice(token, id);
      setMessage({ kind: "ok", text: "Invoice queued for retry." });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Retry failed" });
    } finally {
      setBusy(false);
    }
  }

  function applyFilter(patch: Partial<InvoiceQuery>) {
    const next = { ...query, ...patch };
    onQueryChange(next);
    void onRefresh(next);
  }

  return (
    <section>
      <div className="toolbar">
        <div>
          <h1 className="page-title">Invoice Workspace</h1>
          <p className="page-hint">Ingest XML, digital PDF, scanned, or photographed VAT invoices and route exceptions before ERP posting.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <input ref={inputRef} type="file" accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleFileChange} />
          <button className="btn" onClick={() => onRefresh()} disabled={busy || loading}>Refresh</button>
          <button className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={busy}>
            {busy ? "Uploading..." : "Upload invoice"}
          </button>
        </div>
      </div>

      <div className="metrics-strip" aria-label="Current query counts">
        <div className="metric-cell"><div className="metric-label">Shown invoices</div><div className="metric-value">{counts.total}</div></div>
        <div className="metric-cell"><div className="metric-label">Needs review</div><div className="metric-value">{counts.needsReview}</div></div>
        <div className="metric-cell"><div className="metric-label">Ready for approval</div><div className="metric-value">{counts.ready}</div></div>
        <div className="metric-cell"><div className="metric-label">ERPNext drafts</div><div className="metric-value">{counts.drafts}</div></div>
        <div className="metric-cell"><div className="metric-label">Exceptions / rejected</div><div className="metric-value">{counts.exceptions}</div></div>
      </div>

      {message && <div className={`notice ${message.kind === "err" ? "notice-err" : "notice-ok"}`}>{message.text}</div>}

      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Search invoices"
            placeholder="Search ID, supplier, MST, invoice number, or PO..."
            value={query.q ?? ""}
            onChange={(e) => onQueryChange({ ...query, q: e.target.value })}
            onKeyDown={(e) => { if (e.key === "Enter") void onRefresh(query); }}
          />
          <select aria-label="Filter by status" value={query.status ?? ""} onChange={(e) => applyFilter({ status: e.target.value })}>
            <option value="">All statuses</option>
            <option value="queued">queued</option>
            <option value="needs_review">needs_review</option>
            <option value="ready_for_approval">ready_for_approval</option>
            <option value="approved">approved</option>
            <option value="rejected">rejected</option>
            <option value="draft_created">draft_created</option>
            <option value="failed">failed</option>
          </select>
          <select aria-label="Filter by route" value={query.route ?? ""} onChange={(e) => applyFilter({ route: e.target.value })}>
            <option value="">All routes</option>
            <option value="xml">xml</option>
            <option value="digital_pdf">digital_pdf</option>
            <option value="scan">scan</option>
            <option value="photo">photo</option>
          </select>
          <select aria-label="Filter by exception" value={query.exception ?? ""} onChange={(e) => applyFilter({ exception: e.target.value })}>
            <option value="">All exceptions</option>
            <option value="DUPLICATE_INVOICE">DUPLICATE_INVOICE</option>
            <option value="OVERBILLING_QTY">OVERBILLING_QTY</option>
            <option value="PRICE_MISMATCH">PRICE_MISMATCH</option>
            <option value="ARITHMETIC_MISMATCH">ARITHMETIC_MISMATCH</option>
            <option value="EVIDENCE_UNVERIFIED">EVIDENCE_UNVERIFIED</option>
            <option value="HUMAN_REVIEW_VLM_ROUTE">HUMAN_REVIEW_VLM_ROUTE</option>
          </select>
          <button className="btn" onClick={() => void onRefresh(query)}>Search</button>
          <button className="btn" onClick={() => applyFilter({ q: "", status: "", route: "", exception: "" })}>Clear</button>
        </div>

        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Supplier / MST</th>
                <th>Invoice No.</th>
                <th>PO Ref</th>
                <th>Route</th>
                <th className="num">Total (VND)</th>
                <th>Match</th>
                <th className="num">Reliability</th>
                <th>Status</th>
                <th>Exceptions</th>
                <th>ERP Draft</th>
                <th className="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={12} style={{ textAlign: "center", padding: 32, color: "#4b5c71" }}>Loading invoices...</td></tr>
              ) : rows.length === 0 ? (
                <tr>
                  <td colSpan={12} style={{ textAlign: "center", padding: 36, color: "#4b5c71" }}>
                    No invoices match this view. Upload an invoice or clear active filters.
                  </td>
                </tr>
              ) : (
                rows.map((r) => (
                  <tr key={r.id}>
                    <td><strong>{r.document_id}</strong><br /><span style={{ fontSize: 12, color: "#4b5c71" }}>{r.filename}</span></td>
                    <td>{r.seller_name ?? "—"}<br /><span style={{ fontSize: 12, color: "#4b5c71", fontVariantNumeric: "tabular-nums" }}>{r.seller_tax_id ?? "—"}</span></td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.invoice_number ?? "—"}</td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.po_reference ?? "—"}</td>
                    <td><span className="pill pill-neutral">{r.route}</span></td>
                    <td className="num">{r.total_amount ?? "—"}</td>
                    <td><span className={matchClass(r.match_status)}>{r.match_status}</span></td>
                    <td className="num">
                      {r.reliability_score != null ? (
                        <span title={`Score type: ${r.reliability_kind ?? "heuristic"}`}>
                          {(r.reliability_score * 100).toFixed(0)}%
                        </span>
                      ) : "—"}
                    </td>
                    <td><span className={statusClass(r.status)}>{r.status}</span></td>
                    <td>
                      <div className="reason-wrap">
                        {(r.reason_codes ?? []).slice(0, 3).map((code) => (
                          <span key={code} className="pill pill-warn">{code}</span>
                        ))}
                        {(r.reason_codes ?? []).length > 3 && (
                          <span className="pill pill-neutral">+{r.reason_codes.length - 3}</span>
                        )}
                      </div>
                    </td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.erp_draft_id ?? "—"}</td>
                    <td className="num">
                      <div style={{ display: "inline-flex", gap: 6 }}>
                        <button className="btn" onClick={() => onOpen(r.id)}>Review</button>
                        {r.status === "failed" && <button className="btn btn-danger" onClick={() => handleRetry(r.id)}>Retry</button>}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
