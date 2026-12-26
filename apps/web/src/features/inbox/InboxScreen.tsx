import React, { useRef, useState } from "react";
import { InvoiceQuery, InvoiceRow, formatVnd, retryInvoice, uploadInvoiceFile } from "../../api";

interface Props {
  token: string;
  rows: InvoiceRow[];
  loading: boolean;
  query: InvoiceQuery;
  onQueryChange: (next: InvoiceQuery) => void;
  onOpen: (id: number) => void;
  onRefresh: (override?: InvoiceQuery) => Promise<void>;
}

const STATUS_LABEL: Record<string, string> = {
  queued: "Đang xử lý",
  needs_review: "Cần rà soát",
  ready_for_approval: "Sẵn sàng duyệt",
  approved: "Đã duyệt",
  rejected: "Từ chối",
  draft_created: "Đã tạo nháp ERP",
  failed: "Lỗi xử lý",
};

const MATCH_LABEL: Record<string, string> = {
  matched: "Khớp PO",
  partial_receipt_ok: "Nhận hàng một phần",
  exception: "Lệch đối soát",
  missing_po: "Thiếu PO",
  po_not_found: "Không thấy PO",
  pending_po: "Chờ đối soát",
};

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
      setMessage({ kind: "ok", text: `Đã tải lên ${created.document_id} và đưa vào hàng đợi kiểm tra.` });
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
          <p className="page-hint">Tiếp nhận hóa đơn XML, PDF điện tử, bản scan hoặc ảnh chụp và rà soát trước khi tạo nháp ERPNext.</p>
        </div>
        <div className="btn-group">
          <input ref={inputRef} type="file" accept=".xml,.pdf,.png,.jpg,.jpeg,.webp" style={{ display: "none" }} onChange={handleFileChange} />
          <button className="btn" onClick={() => onRefresh()} disabled={busy || loading}>Làm mới</button>
          <button className="btn btn-primary" onClick={() => inputRef.current?.click()} disabled={busy}>
            {busy ? "Đang tải..." : "Tải hóa đơn lên"}
          </button>
        </div>
      </div>

      <div className="counts-strip" aria-label="Thống kê danh sách hiện tại">
        <div className="count-box"><div className="count-label">Đang hiển thị</div><div className="count-val">{counts.total}</div></div>
        <div className="count-box"><div className="count-label">Cần rà soát</div><div className="count-val">{counts.needsReview}</div></div>
        <div className="count-box"><div className="count-label">Sẵn sàng duyệt</div><div className="count-val">{counts.ready}</div></div>
        <div className="count-box"><div className="count-label">Nháp ERPNext</div><div className="count-val">{counts.drafts}</div></div>
        <div className="count-box"><div className="count-label">Cảnh báo / Từ chối</div><div className="count-val">{counts.exceptions}</div></div>
      </div>

      {message && <div className={`notice ${message.kind === "err" ? "notice-err" : "notice-ok"}`}>{message.text}</div>}

      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Tìm kiếm hóa đơn"
            placeholder="Tìm theo mã chứng từ, nhà cung cấp, MST, số HĐ, số PO..."
            value={query.q ?? ""}
            onChange={(e) => onQueryChange({ ...query, q: e.target.value })}
            onKeyDown={(e) => { if (e.key === "Enter") void onRefresh(query); }}
          />
          <select aria-label="Lọc trạng thái" value={query.status ?? ""} onChange={(e) => applyFilter({ status: e.target.value })}>
            <option value="">Tất cả trạng thái</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select aria-label="Lọc nguồn chứng từ" value={query.route ?? ""} onChange={(e) => applyFilter({ route: e.target.value })}>
            <option value="">Tất cả nguồn</option>
            <option value="xml">XML</option>
            <option value="digital_pdf">PDF điện tử</option>
            <option value="scan">Bản scan</option>
            <option value="photo">Ảnh chụp</option>
          </select>
          <select aria-label="Lọc cảnh báo" value={query.exception ?? ""} onChange={(e) => applyFilter({ exception: e.target.value })}>
            <option value="">Tất cả cảnh báo</option>
            <option value="DUPLICATE_INVOICE">Hóa đơn trùng</option>
            <option value="OVERBILLING_QTY">Vượt SL so với PO</option>
            <option value="PRICE_MISMATCH">Chênh lệch đơn giá</option>
            <option value="ARITHMETIC_MISMATCH">Sai số cộng tổng</option>
            <option value="EVIDENCE_UNVERIFIED">Thiếu chứng cứ gốc</option>
          </select>
          <button className="btn" onClick={() => void onRefresh(query)}>Tìm</button>
          <button className="btn" onClick={() => applyFilter({ q: "", status: "", route: "", exception: "" })}>Xóa lọc</button>
        </div>

        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Chứng từ</th>
                <th>Nhà cung cấp / MST</th>
                <th>Số HĐ</th>
                <th>Đơn mua hàng</th>
                <th>Nguồn</th>
                <th className="num">Tổng tiền</th>
                <th>Đối soát PO</th>
                <th>Trạng thái</th>
                <th>Cảnh báo</th>
                <th>Nháp ERP</th>
                <th className="num">Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={11} style={{ textAlign: "center", padding: 30, color: "#5c6662" }}>Đang tải danh sách hóa đơn...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={11} style={{ textAlign: "center", padding: 36, color: "#5c6662" }}>Chưa có hóa đơn phù hợp. Tải hóa đơn lên hoặc xóa bộ lọc đang áp dụng.</td></tr>
              ) : rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.document_id}</strong><br /><span style={{ fontSize: 12, color: "#5c6662" }}>{r.filename}</span></td>
                  <td>{r.seller_name ?? "—"}<br /><span style={{ fontSize: 12, color: "#5c6662", fontVariantNumeric: "tabular-nums" }}>{r.seller_tax_id ?? "—"}</span></td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.invoice_number ?? "—"}</td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.po_reference ?? "—"}</td>
                  <td><span className="pill pill-neutral pill-sq">{r.route}</span></td>
                  <td className="num">{formatVnd(r.total_amount)}</td>
                  <td><span className={matchClass(r.match_status)}>{MATCH_LABEL[r.match_status] ?? r.match_status}</span></td>
                  <td><span className={statusClass(r.status)}>{STATUS_LABEL[r.status] ?? r.status}</span></td>
                  <td>
                    <div className="reason-wrap">
                      {(r.reason_codes ?? []).slice(0, 2).map((code) => <span key={code} className="pill pill-warn pill-sq">{code}</span>)}
                      {(r.reason_codes ?? []).length > 2 && <span className="pill pill-neutral pill-sq">+{r.reason_codes.length - 2}</span>}
                    </div>
                  </td>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.erp_draft_id ?? "—"}</td>
                  <td className="num">
                    <div style={{ display: "inline-flex", gap: 6 }}>
                      <button className="btn" onClick={() => onOpen(r.id)}>Kiểm tra</button>
                      {r.status === "failed" && <button className="btn btn-danger" onClick={() => handleRetry(r.id)}>Thử lại</button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
