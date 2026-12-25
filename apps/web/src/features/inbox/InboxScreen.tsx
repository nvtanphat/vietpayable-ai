import React, { useRef, useState } from "react";
import { InvoiceRow, uploadInvoiceFile, retryInvoice } from "../../api";

interface Props {
  token: string;
  rows: InvoiceRow[];
  onOpen: (id: number) => void;
  onRefresh: () => Promise<void>;
}

function statusClass(status: string): string {
  if (status === "approved" || status === "draft_created" || status === "ready_for_approval") return "pill pill-ok";
  if (status === "needs_review" || status === "queued") return "pill pill-warn";
  if (status === "failed") return "pill pill-err";
  return "pill pill-neutral";
}

export function InboxScreen({ token, rows, onOpen, onRefresh }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  async function handleFileChange(ev: React.ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const created = await uploadInvoiceFile(token, file);
      setMessage({ kind: "ok", text: `Đã tải lên ${created.document_id} và đưa vào hàng đợi xử lý.` });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Tải lên thất bại" });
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
      setMessage({ kind: "ok", text: "Đã xếp hàng xử lý lại." });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Không thể thử lại" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <div className="toolbar">
        <div>
          <h1 className="page-title">Invoice Inbox</h1>
          <p className="page-hint">Upload XML, PDF, scan, or photo supplier invoices and track processing status.</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <input ref={inputRef} type="file" accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleFileChange} />
          <button className="btn" onClick={() => onRefresh()} disabled={busy}>Refresh</button>
          <button className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={busy}>
            {busy ? "Uploading..." : "Upload invoice"}
          </button>
        </div>
      </div>

      {message && <div className={`notice ${message.kind === "err" ? "notice-err" : "notice-ok"}`}>{message.text}</div>}

      <div className="panel">
        <table className="ledger-table">
          <thead>
            <tr>
              <th>Document</th>
              <th>Invoice No.</th>
              <th>Seller MST</th>
              <th>Route</th>
              <th className="num">Total (VND)</th>
              <th>Status</th>
              <th>Exceptions</th>
              <th>ERP Draft</th>
              <th className="num">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={9} style={{ textAlign: "center", padding: 36, color: "#64748b" }}>
                  No invoices yet. Select "Upload invoice" to begin processing.
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.document_id}</strong><br /><span style={{ fontSize: 12, color: "#64748b" }}>{r.filename}</span></td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.invoice_number ?? "—"}</td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.seller_tax_id ?? "—"}</td>
                  <td><span className="pill pill-neutral">{r.route}</span></td>
                  <td className="num">{r.total_amount ?? "—"}</td>
                  <td><span className={statusClass(r.status)}>{r.status}</span></td>
                  <td>
                    <div className="reason-wrap">
                      {(r.reason_codes ?? []).slice(0, 3).map((code) => (
                        <span key={code} className="pill pill-warn">{code}</span>
                      ))}
                    </div>
                  </td>
                  <td>{r.erp_draft_id ?? "—"}</td>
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
    </section>
  );
}
