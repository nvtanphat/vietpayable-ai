import { useEffect, useState } from "react";
import {
  AuthSession,
  InvoiceDetail,
  LineItemEdit,
  approveInvoice,
  createErpDraft,
  downloadExport,
  fetchHealthPolicy,
  fetchInvoiceDetail,
  fetchPurchaseOrders,
  fetchSuppliers,
  formatVnd,
  rejectInvoice,
  rematchInvoice,
  saveCorrections,
} from "../../api";
import { MATCH_VI, STATUS_VI, formatAmountInput, prettyFormatXml, stripAmountFormatting, translateReason, valuesEqual, visibleWarningCodes } from "../../labels";
import { AuditHistoryTab } from "./AuditHistoryTab";
import { DocumentViewer, EvidenceBox } from "./DocumentViewer";
import { LineItemsEditor } from "./LineItemsEditor";
import { PoMatchTab } from "./PoMatchTab";
import { HEADER_FIELDS, MONEY_KEYS, ReviewHeaderForm } from "./ReviewHeaderForm";

interface Props {
  session: AuthSession;
  invoiceId: number;
  onBack: () => void;
}

function statusTagClass(st: string): string {
  if (st === "approved" || st === "draft_created" || st === "ready_for_approval") return "status-tag tag-ok";
  if (st === "needs_review" || st === "queued") return "status-tag tag-warn";
  if (st === "rejected" || st === "failed") return "status-tag tag-err";
  return "status-tag tag-neutral";
}

function toLineEdits(raw: Array<Record<string, { raw?: string; normalized?: string | number | null }>>): LineItemEdit[] {
  return raw.map((ln, idx) => ({
    row_id: String(ln.row_id ?? idx + 1),
    sku: String(ln.sku?.normalized ?? ""),
    description: String(ln.description?.normalized ?? ""),
    uom: String(ln.uom?.normalized ?? ""),
    quantity: String(ln.quantity?.normalized ?? "0"),
    unit_price: String(ln.unit_price?.normalized ?? "0"),
    line_amount: String(ln.line_amount?.normalized ?? "0"),
    vat_rate: String(ln.vat_rate?.normalized ?? "0"),
  }));
}

export function ReviewScreen({ session, invoiceId, onBack }: Props) {
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [baseline, setBaseline] = useState<Record<string, string>>({});
  const [lineDraft, setLineDraft] = useState<LineItemEdit[]>([]);
  const [linesDirty, setLinesDirty] = useState(false);
  const [blockingCatalog, setBlockingCatalog] = useState<string[]>([]);
  const [supplierOpts, setSupplierOpts] = useState<string[]>([]);
  const [poOpts, setPoOpts] = useState<string[]>([]);
  const [tab, setTab] = useState<"info" | "po" | "history">("info");
  const [reason, setReason] = useState("");
  const [showReject, setShowReject] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [zoom, setZoom] = useState(100);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [xmlText, setXmlText] = useState<string | null>(null);
  const [pageNum, setPageNum] = useState(1);
  const [activeField, setActiveField] = useState<string | null>(null);

  async function loadPage(route: string, page: number) {
    const isXml = route === "xml";
    const endpoint = isXml ? `/api/invoices/${invoiceId}/file` : `/api/invoices/${invoiceId}/page-image?page=${page}`;
    const resp = await fetch(endpoint, { headers: { Authorization: `Bearer ${session.access_token}` } });
    if (!resp.ok) return;
    if (isXml) {
      setXmlText(prettyFormatXml(await resp.text()));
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
    for (const f of HEADER_FIELDS) {
      const val = (data.invoice as unknown as Record<string, unknown>)[f.key];
      const raw = val == null ? "" : String(val);
      next[f.key] = MONEY_KEYS.has(f.key) ? formatAmountInput(raw) : raw;
    }
    setDraft(next);
    setBaseline(next);
    setLineDraft(toLineEdits(data.invoice.extracted_json?.line_items ?? []));
    setLinesDirty(false);
    await loadPage(data.invoice.route, targetPage);
  }

  useEffect(() => {
    fetchHealthPolicy().then((p) => setBlockingCatalog(p.blockingApprovalCodes)).catch(() => setBlockingCatalog([]));
    fetchSuppliers(session.access_token).then((l) => setSupplierOpts(Array.from(new Set(l.map((s) => s.name).filter(Boolean))).sort())).catch(() => setSupplierOpts([]));
    fetchPurchaseOrders(session.access_token).then((l) => setPoOpts(Array.from(new Set(l.map((p) => p.po_number).filter(Boolean))).sort())).catch(() => setPoOpts([]));
  }, [session.access_token]);

  useEffect(() => {
    load().catch((e) => setMsg({ kind: "err", text: String(e) }));
    return () => {
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [invoiceId]);

  const headerDirty = HEADER_FIELDS.some((f) => {
    const a = MONEY_KEYS.has(f.key) ? stripAmountFormatting(draft[f.key] ?? "") : (draft[f.key] ?? "");
    const b = MONEY_KEYS.has(f.key) ? stripAmountFormatting(baseline[f.key] ?? "") : (baseline[f.key] ?? "");
    return !valuesEqual(a, b);
  });
  const hasUnsaved = headerDirty || linesDirty;

  function buildPayload(): Record<string, string | null> {
    const out: Record<string, string | null> = {};
    for (const f of HEADER_FIELDS) {
      const v = draft[f.key] ?? "";
      out[f.key] = MONEY_KEYS.has(f.key) ? stripAmountFormatting(v) : v;
    }
    return out;
  }

  async function runAction(fn: () => Promise<string | void>, okText: string) {
    setBusy(true);
    setMsg(null);
    try {
      const custom = await fn();
      await load();
      setMsg({ kind: "ok", text: custom || okText });
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : "Thao tác thất bại" });
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    function onKeyDown(ev: KeyboardEvent) {
      const target = ev.target as HTMLElement | null;
      const inField = target !== null && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName);
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") {
        ev.preventDefault();
        if (detail && detail.invoice.status !== "draft_created" && !busy && reason.trim().length >= 3) {
          void runAction(
            () => saveCorrections(session.access_token, detail.invoice.id, detail.invoice.version, reason.trim(), buildPayload(), linesDirty ? lineDraft : undefined),
            "Đã lưu bản nháp"
          );
        }
      } else if (ev.key === "Escape") {
        if (showReject) setShowReject(false);
        else if (inField && target) target.blur();
        else onBack();
      } else if (!inField && ev.key === "[" && detail && xmlText === null && pageNum > 1) {
        const p = pageNum - 1;
        setPageNum(p);
        void loadPage(detail.invoice.route, p);
      } else if (!inField && ev.key === "]" && detail && xmlText === null && pageNum < (detail.invoice.page_count ?? 1)) {
        const p = pageNum + 1;
        setPageNum(p);
        void loadPage(detail.invoice.route, p);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [detail, busy, reason, showReject, xmlText, pageNum, draft, lineDraft, linesDirty]);

  if (!detail) return <div className="notice">{msg?.text ?? "Đang tải chứng từ..."}</div>;

  const inv = detail.invoice;
  const evJson = inv.evidence_json ?? {};
  const origJson = inv.original_extracted_json ?? {};
  const warnCodes = visibleWarningCodes(inv.reason_codes);
  const blockingErrors = (inv.reason_codes ?? []).filter((c) => blockingCatalog.includes(c));
  const locked = inv.status === "draft_created";
  const pageCount = inv.page_count ?? 1;
  const scale = inv.preview_scale ?? 1.0;
  const hasPoWarn = inv.match_status === "exception" || inv.match_status === "po_not_found" || inv.match_status === "missing_po";
  const bannerText = hasPoWarn ? (MATCH_VI[inv.match_status] ?? inv.match_status) : warnCodes.length > 0 ? translateReason(warnCodes[0]) : "";
  const approveBlocked = busy || locked || inv.status === "approved" || hasUnsaved || blockingErrors.length > 0;

  const boxes: EvidenceBox[] = [];
  for (const f of HEADER_FIELDS) {
    const ind = evJson[f.key];
    const ext = (inv.extracted_json ?? {})[f.key] as { evidence?: { page?: number | null; polygon?: number[][] | null } } | undefined;
    const poly = ind?.polygon ?? ext?.evidence?.polygon;
    if (poly && poly.length === 4 && (ind?.page ?? ext?.evidence?.page ?? 1) === pageNum) {
      const xs = poly.map((p) => Number(p[0]));
      const ys = poly.map((p) => Number(p[1]));
      boxes.push({ key: f.key, label: f.label, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale });
    }
  }
  for (const [evKey, ind] of Object.entries(evJson)) {
    if (!evKey.startsWith("line.") || !ind.polygon || ind.polygon.length !== 4 || (ind.page ?? 1) !== pageNum) continue;
    const xs = ind.polygon.map((p) => Number(p[0]));
    const ys = ind.polygon.map((p) => Number(p[1]));
    const gid = evKey.split(".").slice(0, 2).join(".");
    boxes.push({ key: gid, label: `Dòng ${gid.split(".")[1]}`, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale });
  }

  async function handleDownloadSource() {
    const resp = await fetch(`/api/invoices/${inv.id}/file`, { headers: { Authorization: `Bearer ${session.access_token}` } });
    if (!resp.ok) return;
    const url = URL.createObjectURL(await resp.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = inv.filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  const lastEvent = detail.audit_events[0];
  return (
    <section>
      <div className="breadcrumb">
        <button onClick={onBack}>Hóa đơn</button> <span>/</span> <strong>{inv.document_id}</strong>
      </div>
      <div className="page-head">
        <div className="page-title-row">
          <h1 className="page-title">Kiểm tra hóa đơn</h1>
          <span className={statusTagClass(inv.status)}>{STATUS_VI[inv.status] ?? inv.status}</span>
        </div>
        <div className="btn-group">
          <button className="btn" disabled={busy || locked || reason.trim().length < 3} onClick={() => void runAction(() => saveCorrections(session.access_token, inv.id, inv.version, reason.trim(), buildPayload(), linesDirty ? lineDraft : undefined), "Đã lưu bản nháp")}>
            Lưu nháp
          </button>
          {session.role === "approver" && (
            <>
              <button className="btn btn-quiet" disabled={busy || locked} onClick={() => setShowReject((v) => !v)}>Từ chối</button>
              <button
                className="btn btn-primary"
                disabled={approveBlocked}
                title={hasUnsaved ? "Hãy lưu bản nháp trước khi duyệt" : blockingErrors.length > 0 ? `Bị chặn bởi: ${blockingErrors.map(translateReason).join(", ")}` : undefined}
                onClick={() => void runAction(() => approveInvoice(session.access_token, inv.id, inv.version), "Đã duyệt hóa đơn.")}
              >
                Duyệt hóa đơn
              </button>
              {inv.status === "approved" && (
                <button className="btn btn-outline-accent" disabled={busy} onClick={() => void runAction(async () => { const r = await createErpDraft(session.access_token, inv.id); return `Đã tạo nháp ERPNext: ${r.erp_draft_id}`; }, "Đã tạo nháp ERPNext.")}>
                  Tạo nháp ERPNext
                </button>
              )}
            </>
          )}
        </div>
      </div>

      <div className="summary-ribbon">
        <div className="ribbon-item">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6" /></svg>
          <span>Nhà cung cấp:</span><strong title={inv.seller_name ?? ""}>{inv.seller_name ?? "—"}</strong>
        </div>
        <div className="ribbon-item">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3z" /><path d="M9 8h6M9 12h6" /></svg>
          <span>Số hóa đơn:</span><strong>{inv.invoice_number ?? "—"}</strong>
        </div>
        <div className="ribbon-item">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></svg>
          <span>Ngày lập:</span><strong>{inv.invoice_date ?? "—"}</strong>
        </div>
        <div className="ribbon-item">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M15 9.5c-.6-1-1.7-1.5-3-1.5-1.7 0-3 1-3 2.2s1.2 1.8 3 2.1 3 .9 3 2.2-1.3 2.5-3 2.5c-1.4 0-2.5-.5-3.2-1.5M12 6.5v11" /></svg>
          <span>Tổng tiền:</span><strong>{formatVnd(inv.total_amount)}</strong>
        </div>
      </div>

      {(hasUnsaved || blockingErrors.length > 0) && !locked && (
        <div className="notice notice-warn">
          {hasUnsaved
            ? "Có thay đổi chưa lưu. Nhập ghi chú chỉnh sửa và bấm Lưu nháp (hoặc Ctrl+S) trước khi duyệt."
            : `Chưa thể duyệt do lỗi nghiệp vụ: ${blockingErrors.map(translateReason).join("; ")}.`}
        </div>
      )}

      {showReject && !locked && (
        <div className="reject-bar">
          <label htmlFor="rej-reason" style={{ fontWeight: 600, color: "#9e2a2b" }}>Lý do từ chối:</label>
          <input id="rej-reason" value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Ghi rõ lý do từ chối hóa đơn..." />
          <button className="btn btn-sm btn-quiet" disabled={busy || rejectReason.trim().length < 3} onClick={() => void runAction(async () => { await rejectInvoice(session.access_token, inv.id, inv.version, rejectReason.trim()); setShowReject(false); }, "Đã từ chối hóa đơn.")}>
            Xác nhận từ chối
          </button>
        </div>
      )}

      {msg && <div className={`notice ${msg.kind === "err" ? "notice-err" : "notice-ok"}`}>{msg.text}</div>}

      <div className="review-grid">
        <DocumentViewer
          filename={inv.filename}
          xmlText={xmlText}
          previewUrl={previewUrl}
          pageNum={pageNum}
          pageCount={pageCount}
          zoom={zoom}
          boxes={boxes}
          activeField={activeField}
          onPageChange={(p) => { setPageNum(p); void loadPage(inv.route, p); }}
          onZoomChange={setZoom}
          onDownload={() => void handleDownloadSource()}
        />

        <div className="panel">
          <div className="tabs-bar" role="tablist">
            <button role="tab" aria-selected={tab === "info"} className={`tab-btn ${tab === "info" ? "active" : ""}`} onClick={() => setTab("info")}>Thông tin hóa đơn</button>
            <button role="tab" aria-selected={tab === "po"} className={`tab-btn ${tab === "po" ? "active" : ""}`} onClick={() => setTab("po")}>Đối soát PO</button>
            <button role="tab" aria-selected={tab === "history"} className={`tab-btn ${tab === "history" ? "active" : ""}`} onClick={() => setTab("history")}>Lịch sử ({detail.audit_events.length})</button>
          </div>

          {tab === "info" && (
            <div className="tab-body">
              <ReviewHeaderForm
                draft={draft}
                reason={reason}
                locked={locked}
                evJson={evJson}
                origJson={origJson}
                supplierOpts={supplierOpts}
                poOpts={poOpts}
                onDraftChange={(k, v) => setDraft({ ...draft, [k]: v })}
                onReasonChange={setReason}
                onFocusField={setActiveField}
                onBlurField={(k) => setActiveField((cur) => (cur === k ? null : cur))}
              />
              <LineItemsEditor
                items={lineDraft}
                locked={locked}
                activeLineKey={activeField}
                subtotalRaw={draft.subtotal_amount ?? "0"}
                taxRaw={draft.total_tax_amount ?? "0"}
                totalRaw={draft.total_amount ?? "0"}
                onChange={(next) => { setLineDraft(next); setLinesDirty(true); }}
                onSelectLine={(rid) => setActiveField(`line.${rid}`)}
                onRecalcTotals={(sub, tax, tot) => setDraft({ ...draft, subtotal_amount: formatAmountInput(sub), total_tax_amount: formatAmountInput(tax), total_amount: formatAmountInput(tot) })}
              />
              {bannerText && (
                <div className="warn-banner">
                  <span>{bannerText}</span>
                  <button className="btn-link" onClick={() => setTab("po")}>Xem đối soát &rsaquo;</button>
                </div>
              )}
              <div className="totals-box">
                <div className="total-line"><span>Cộng tiền hàng (chưa thuế)</span><span>{formatVnd(stripAmountFormatting(draft.subtotal_amount ?? ""))}</span></div>
                <div className="total-line"><span>Thuế GTGT</span><span>{formatVnd(stripAmountFormatting(draft.total_tax_amount ?? ""))}</span></div>
                <div className="total-line total-grand"><span>Tổng tiền thanh toán</span><span>{formatVnd(stripAmountFormatting(draft.total_amount ?? ""))}</span></div>
              </div>
              <div className="sub-actions">
                <span style={{ fontSize: 12, color: "#5d6864" }}>
                  {inv.erp_draft_id ? `Nháp ERPNext: ${inv.erp_draft_id}` : `Phiên bản v${inv.version}${hasUnsaved ? " · Chưa lưu" : ""}`}
                </span>
                <div className="btn-group">
                  <button className="btn btn-sm" onClick={() => downloadExport(session.access_token, inv.id, "json", inv.document_id)}>Xuất JSON</button>
                  <button className="btn btn-sm" onClick={() => downloadExport(session.access_token, inv.id, "xlsx", inv.document_id)}>Xuất Excel</button>
                </div>
              </div>
            </div>
          )}

          {tab === "po" && (
            <PoMatchTab
              token={session.access_token}
              sellerTaxId={inv.seller_tax_id}
              currentPo={inv.po_reference}
              matchStatus={inv.match_status}
              matchLines={inv.match_json?.lines ?? []}
              warnCodes={warnCodes}
              locked={locked}
              busy={busy}
              onRematch={(poRef) => void runAction(async () => { const r = await rematchInvoice(session.access_token, inv.id, inv.version, poRef); return `Đã đối soát lại: ${MATCH_VI[r.match_status] ?? r.match_status}`; }, "Đã đối soát lại.")}
            />
          )}

          {tab === "history" && <AuditHistoryTab events={detail.audit_events} />}
        </div>
      </div>

      <div className="status-footer">
        <span>{inv.erp_draft_id ? `Đã lưu bản nháp ERPNext ${inv.erp_draft_id}` : `Trạng thái: ${STATUS_VI[inv.status] ?? inv.status}`}</span>
        <span>{lastEvent ? `Cập nhật lúc ${lastEvent.created_at}` : ""}</span>
      </div>
    </section>
  );
}
