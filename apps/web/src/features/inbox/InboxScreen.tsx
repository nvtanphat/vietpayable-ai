import React, { useEffect, useRef, useState } from "react";
import {
  InvoiceQuery,
  InvoiceRow,
  exportInvoicesBatch,
  fetchInvoices,
  fetchReasonCodes,
  formatVnd,
  retryInvoice,
  uploadInvoiceFile,
} from "../../api";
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

const PAGE_SIZE = 50;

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
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [reasonCatalog, setReasonCatalog] = useState<string[]>([]);
  const [dupDocId, setDupDocId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    fetchReasonCodes().then(setReasonCatalog).catch(() => setReasonCatalog([]));
  }, []);

  const allReasons = Array.from(
    new Set([...reasonCatalog, ...rows.flatMap((r) => visibleWarningCodes(r.reason_codes)), ...(query.exception ? [query.exception] : [])])
  ).filter((c) => c !== "MATCHED" && c !== "PARTIAL_RECEIPT_OK").sort();

  const statusCounts = {
    all: rows.length,
    needs_review: rows.filter((r) => r.status === "needs_review").length,
    ready_for_approval: rows.filter((r) => r.status === "ready_for_approval").length,
    draft_created: rows.filter((r) => r.status === "draft_created").length,
    rejected: rows.filter((r) => r.status === "rejected" || r.status === "failed").length,
  };

  const allChecked = rows.length > 0 && rows.every((r) => selectedIds.includes(r.id));
  const offset = query.offset ?? 0;

  async function handleFileChange(ev: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(ev.target.files ?? []);
    if (files.length === 0) return;
    setBusy(true);
    setMessage(null);
    setDupDocId(null);
    let okCount = 0;
    const errs: string[] = [];
    for (const file of files) {
      try {
        await uploadInvoiceFile(token, file);
        okCount += 1;
      } catch (err) {
        const text = err instanceof Error ? err.message : "Tải hóa đơn thất bại";
        const m = text.match(/INV-[A-F0-9]+/);
        if (m) setDupDocId(m[0]);
        errs.push(`${file.name}: ${text}`);
      }
    }
    if (errs.length === 0) {
      setMessage({ kind: "ok", text: `Đã tải lên ${okCount} hóa đơn.` });
    } else {
      setMessage({ kind: "err", text: `${okCount > 0 ? `Thành công ${okCount}. ` : ""}${errs.join(" | ")}` });
    }
    await onRefresh();
    setBusy(false);
    if (inputRef.current) inputRef.current.value = "";
  }

  async function openDuplicate(docId: string) {
    const found = await fetchInvoices(token, { q: docId, limit: 5 });
    const exact = found.find((r) => r.document_id === docId) ?? found[0];
    if (exact) onOpen(exact.id);
  }

  async function handleBatchExport() {
    if (selectedIds.length === 0) return;
    setBusy(true);
    setMessage(null);
    try {
      await exportInvoicesBatch(token, selectedIds);
      setMessage({ kind: "ok", text: `Đã xuất bảng kê Excel cho ${selectedIds.length} hóa đơn.` });
    } catch (err) {
      setMessage({ kind: "err", text: err instanceof Error ? err.message : "Xuất bảng kê thất bại" });
    } finally {
      setBusy(false);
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
    const next = { ...query, offset: 0, ...patch };
    onQueryChange(next);
    setSelectedIds([]);
    void onRefresh(next);
  }

  function toggleOne(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Danh sách hóa đơn</h1>
          <p className="page-hint">Tiếp nhận, kiểm tra chứng từ và đối soát đơn mua hàng trước khi tạo nháp ERPNext.</p>
        </div>
        <div className="btn-group">
          <input ref={inputRef} type="file" multiple accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleFileChange} />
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
          <button key={t.key || "all"} role="tab" aria-selected={(query.status ?? "") === t.key} className={`view-tab ${(query.status ?? "") === t.key ? "active" : ""}`} onClick={() => applyFilter({ status: t.key })}>
            {t.label}
            {!query.status && t.count > 0 && <span className="tab-count">({t.count})</span>}
          </button>
        ))}
      </div>

      {message && (
        <div className={`notice ${message.kind === "err" ? "notice-err" : "notice-ok"}`} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
          <span>{message.text}</span>
          {dupDocId && <button type="button" className="btn-link" onClick={() => void openDuplicate(dupDocId)}>Mở hóa đơn gốc ({dupDocId})</button>}
        </div>
      )}

      {selectedIds.length > 0 && (
        <div className="bulk-bar">
          <span>Đã chọn <strong>{selectedIds.length}</strong> hóa đơn</span>
          <div className="btn-group">
            <button type="button" className="btn btn-sm btn-outline-accent" disabled={busy} onClick={() => void handleBatchExport()}>Xuất Excel đã chọn</button>
            <button type="button" className="btn-link" style={{ fontSize: 12.5 }} onClick={() => setSelectedIds([])}>Bỏ chọn</button>
          </div>
        </div>
      )}

      <div className="panel">
        <div className="filter-bar">
          <input type="search" aria-label="Tìm kiếm hóa đơn" placeholder="Tìm mã chứng từ, nhà cung cấp, MST, số HĐ, số PO..." value={query.q ?? ""} onChange={(e) => onQueryChange({ ...query, q: e.target.value })} onKeyDown={(e) => { if (e.key === "Enter") applyFilter({}); }} />
          <select aria-label="Lọc nguồn chứng từ" value={query.route ?? ""} onChange={(e) => applyFilter({ route: e.target.value })}>
            <option value="">Tất cả nguồn</option>
            {Object.entries(ROUTE_VI).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select aria-label="Lọc cảnh báo" value={query.exception ?? ""} onChange={(e) => applyFilter({ exception: e.target.value })}>
            <option value="">Tất cả cảnh báo</option>
            {allReasons.map((code) => <option key={code} value={code}>{translateReason(code)}</option>)}
          </select>
          <select aria-label="Sắp xếp" value={query.sort ?? "newest"} onChange={(e) => applyFilter({ sort: e.target.value })}>
            <option value="newest">Mới nhất</option>
            <option value="date_desc">Ngày hóa đơn mới</option>
            <option value="amount_desc">Tổng tiền giảm dần</option>
            <option value="amount_asc">Tổng tiền tăng dần</option>
            <option value="invoice_number">Số hóa đơn</option>
          </select>
          <button className="btn btn-sm" onClick={() => applyFilter({})}>Tìm</button>
          {(query.q || query.status || query.route || query.exception) && (
            <button className="btn-link" style={{ fontSize: 12.5 }} onClick={() => applyFilter({ q: "", status: "", route: "", exception: "", sort: "newest" })}>Xóa lọc</button>
          )}
        </div>

        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th style={{ width: 32 }}><input type="checkbox" aria-label="Chọn tất cả" checked={allChecked} onChange={() => setSelectedIds(allChecked ? [] : rows.map((r) => r.id))} /></th>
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
                <tr><td colSpan={9} style={{ textAlign: "center", padding: 28, color: "var(--muted)" }}>Đang tải danh sách hóa đơn...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={9} style={{ textAlign: "center", padding: 34, color: "var(--muted)" }}>Chưa có hóa đơn phù hợp. Tải hóa đơn lên hoặc xóa bộ lọc đang áp dụng.</td></tr>
              ) : rows.map((r) => {
                const warns = visibleWarningCodes(r.reason_codes);
                return (
                  <tr key={r.id}>
                    <td><input type="checkbox" aria-label={`Chọn ${r.document_id}`} checked={selectedIds.includes(r.id)} onChange={() => toggleOne(r.id)} /></td>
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

        {(offset > 0 || rows.length >= PAGE_SIZE) && (
          <div className="pager-bar">
            <span className="cell-sub">Hiển thị {rows.length} dòng (từ {offset + 1})</span>
            <div className="btn-group">
              <button className="btn btn-sm" disabled={offset === 0} onClick={() => applyFilter({ offset: Math.max(0, offset - PAGE_SIZE), limit: PAGE_SIZE })}>Trang trước</button>
              <button className="btn btn-sm" disabled={rows.length < PAGE_SIZE} onClick={() => applyFilter({ offset: offset + PAGE_SIZE, limit: PAGE_SIZE })}>Trang sau</button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
