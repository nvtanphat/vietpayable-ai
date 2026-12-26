import React, { useEffect, useRef, useState } from "react";
import { InvoiceQuery, InvoiceRow, fetchReasonCodes, formatVnd, retryInvoice, uploadInvoiceFile } from "../../api";
import { MATCH_VI, ROUTE_VI, STATUS_VI, translateReason, visibleWarningCodes } from "../../labels";

interface Props {
  token: string;
  rows: InvoiceRow[];
  loading: boolean;
  query: InvoiceQuery;
  onQueryChange: (next: InvoiceQuery) => void;
  onOpen: (id: number) => void;
  onRefresh: (override?: InvoiceQuery) => Promise<void>;
}

function statusTagClass(status: string): string {
  if (status === "approved" || status === "draft_created" || status === "ready_for_approval") return "status-tag tag-ok";
  if (status === "needs_review" || status === "queued") return "status-tag tag-warn";
  if (status === "failed" || status === "rejected") return "status-tag tag-err";
  return "status-tag tag-neutral";
}

function matchDotClass(status: string): string {
  if (status === "matched" || status === "partial_receipt_ok") return "dot dot-ok";
  if (status === "exception" || status === "po_not_found") return "dot dot-err";
  return "dot dot-muted";
}

export function InboxScreen({ token, rows, loading, query, onQueryChange, onOpen, onRefresh }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [reasonCatalog, setReasonCatalog] = useState<string[]>([]);
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    fetchReasonCodes().then(setReasonCatalog).catch(() => setReasonCatalog([]));
  }, []);

  const allReasons = Array.from(
    new Set([
      ...reasonCatalog,
      ...rows.flatMap((r) => visibleWarningCodes(r.reason_codes)),
      ...(query.exception ? [query.exception] : []),
    ])
  )
    .filter((c) => c !== "MATCHED" && c !== "PARTIAL_RECEIPT_OK")
    .sort();

  const statusCounts = {
    all: rows.length,
    needs_review: rows.filter((r) => r.status === "needs_review").length,
    ready_for_approval: rows.filter((r) => r.status === "ready_for_approval").length,
    draft_created: rows.filter((r) => r.status === "draft_created").length,
    rejected: rows.filter((r) => r.status === "rejected" || r.status === "failed").length,
  };

  async function handleFileChange(ev: React.ChangeEvent<HTMLInputElement>) {
    const file = ev.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const created = await uploadInvoiceFile(token, file);
      setMessage({ kind: "ok", text: `Đã tải lên ${created.document_id}.` });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Tải hóa đơn thất bại" });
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
      setMessage({ kind: "ok", text: "Đã đưa hóa đơn vào hàng đợi xử lý lại." });
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Không thể xử lý lại" });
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
      <div className="page-head">
        <div>
          <h1 className="page-title">Danh sách hóa đơn</h1>
          <p className="page-hint">Tiếp nhận, kiểm tra chứng từ và đối soát đơn mua hàng trước khi tạo nháp ERPNext.</p>
        </div>
        <div className="btn-group">
          <input ref={inputRef} type="file" accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleFileChange} />
          <button className="btn" onClick={() => onRefresh()} disabled={busy || loading}>Làm mới</button>
          <button className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={busy}>
            {busy ? "Đang tải..." : "Tải hóa đơn lên"}
          </button>
        </div>
      </div>

      <div className="view-tabs" role="tablist" aria-label="Lọc nhanh trạng thái">
        {[
          { key: "", label: "Tất cả", count: statusCounts.all },
          { key: "needs_review", label: "Cần rà soát", count: statusCounts.needs_review },
          { key: "ready_for_approval", label: "Sẵn sàng duyệt", count: statusCounts.ready_for_approval },
          { key: "draft_created", label: "Đã tạo nháp", count: statusCounts.draft_created },
          { key: "rejected", label: "Từ chối / Lỗi", count: statusCounts.rejected },
        ].map((t) => (
          <button
            key={t.key || "all"}
            role="tab"
            aria-selected={(query.status ?? "") === t.key}
            className={`view-tab ${(query.status ?? "") === t.key ? "active" : ""}`}
            onClick={() => applyFilter({ status: t.key })}
          >
            {t.label}
            {!query.status && t.count > 0 && <span className="tab-count">({t.count})</span>}
          </button>
        ))}
      </div>

      {message && <div className={`notice ${message.kind === "err" ? "notice-err" : "notice-ok"}`}>{message.text}</div>}

      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Tìm kiếm hóa đơn"
            placeholder="Tìm mã chứng từ, nhà cung cấp, MST, số HĐ, số PO..."
            value={query.q ?? ""}
            onChange={(e) => onQueryChange({ ...query, q: e.target.value })}
            onKeyDown={(e) => { if (e.key === "Enter") void onRefresh(query); }}
          />
          <select aria-label="Lọc nguồn chứng từ" value={query.route ?? ""} onChange={(e) => applyFilter({ route: e.target.value })}>
            <option value="">Tất cả nguồn</option>
            {Object.entries(ROUTE_VI).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select aria-label="Lọc cảnh báo" value={query.exception ?? ""} onChange={(e) => applyFilter({ exception: e.target.value })}>
            <option value="">Tất cả cảnh báo</option>
            {allReasons.map((code) => <option key={code} value={code}>{translateReason(code)}</option>)}
          </select>
          <button className="btn btn-sm" onClick={() => void onRefresh(query)}>Tìm</button>
          {(query.q || query.status || query.route || query.exception) && (
            <button className="btn-link" style={{ fontSize: 12.5 }} onClick={() => applyFilter({ q: "", status: "", route: "", exception: "" })}>Xóa lọc</button>
          )}
        </div>

        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Chứng từ</th>
                <th>Nhà cung cấp</th>
                <th>Số HĐ</th>
                <th>Đơn PO</th>
                <th className="num">Tổng tiền</th>
                <th>Đối soát</th>
                <th>Trạng thái</th>
                <th className="num">Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {loading && rows.length === 0 ? (
                <tr><td colSpan={8} style={{ textAlign: "center", padding: 28, color: "#5a6460" }}>Đang tải danh sách hóa đơn...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={8} style={{ textAlign: "center", padding: 34, color: "#5a6460" }}>Chưa có hóa đơn phù hợp. Tải hóa đơn lên hoặc xóa bộ lọc đang áp dụng.</td></tr>
              ) : rows.map((r) => {
                const warns = visibleWarningCodes(r.reason_codes);
                return (
                  <tr key={r.id}>
                    <td>
                      <div className="cell-primary">{r.document_id}</div>
                      <div className="cell-sub">{r.filename} ({ROUTE_VI[r.route] ?? r.route})</div>
                    </td>
                    <td>
                      <div className="cell-ellipsis" title={r.seller_name ?? ""}>{r.seller_name ?? "—"}</div>
                      <div className="cell-sub" style={{ fontVariantNumeric: "tabular-nums" }}>{r.seller_tax_id ?? "—"}</div>
                    </td>
                    <td style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>{r.invoice_number ?? "—"}</td>
                    <td style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
                      {r.po_reference ?? "—"}
                      {r.erp_draft_id && <div className="cell-sub">{r.erp_draft_id}</div>}
                    </td>
                    <td className="num">{formatVnd(r.total_amount)}</td>
                    <td>
                      <span className="state-dot">
                        <span className={matchDotClass(r.match_status)} />
                        {MATCH_VI[r.match_status] ?? r.match_status}
                      </span>
                      {warns.length > 0 && (
                        <div className="cell-warn" title={warns.join(", ")}>
                          {translateReason(warns[0])}{warns.length > 1 ? ` (+${warns.length - 1})` : ""}
                        </div>
                      )}
                    </td>
                    <td><span className={statusTagClass(r.status)}>{STATUS_VI[r.status] ?? r.status}</span></td>
                    <td className="num">
                      <div className="row-actions">
                        <button className="btn btn-sm" onClick={() => onOpen(r.id)}>Kiểm tra</button>
                        {r.status === "failed" && <button className="btn btn-sm btn-quiet" onClick={() => handleRetry(r.id)}>Thử lại</button>}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
