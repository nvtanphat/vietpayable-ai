import { useEffect, useState } from "react";
import {
  AuthSession,
  InvoiceDetail,
  LineItemEdit,
  approveInvoice,
  createErpDraft,
  downloadExport,
  fetchInvoiceDetail,
  fetchPurchaseOrders,
  fetchSuppliers,
  formatVnd,
  rejectInvoice,
  rematchInvoice,
  saveCorrections,
} from "../../api";
import { MATCH_VI, STATUS_VI, formatAmountInput, prettyFormatXml, stripAmountFormatting, translateReason, valuesEqual, visibleWarningCodes } from "../../labels";
import { LineItemsEditor } from "./LineItemsEditor";
import { PoMatchTab } from "./PoMatchTab";

interface Props {
  session: AuthSession;
  invoiceId: number;
  onBack: () => void;
}

const MONEY_KEYS = new Set(["subtotal_amount", "total_tax_amount", "total_amount"]);

const FIELDS: Array<{ key: string; label: string; required?: boolean; full?: boolean }> = [
  { key: "seller_name", label: "Nhà cung cấp", required: true, full: true },
  { key: "seller_tax_id", label: "Mã số thuế", required: true },
  { key: "invoice_date", label: "Ngày lập", required: true },
  { key: "invoice_number", label: "Số hóa đơn", required: true },
  { key: "invoice_series", label: "Ký hiệu", required: true },
  { key: "po_reference", label: "Đơn mua hàng" },
  { key: "subtotal_amount", label: "Tiền hàng (chưa thuế)" },
  { key: "total_tax_amount", label: "Thuế GTGT" },
  { key: "total_amount", label: "Tổng thanh toán", required: true },
];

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
  const [lineDraft, setLineDraft] = useState<LineItemEdit[]>([]);
  const [linesDirty, setLinesDirty] = useState(false);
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
  const [imgSize, setImgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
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
    for (const f of FIELDS) {
      const val = (data.invoice as unknown as Record<string, unknown>)[f.key];
      const raw = val == null ? "" : String(val);
      next[f.key] = MONEY_KEYS.has(f.key) ? formatAmountInput(raw) : raw;
    }
    setDraft(next);
    setLineDraft(toLineEdits(data.invoice.extracted_json?.line_items ?? []));
    setLinesDirty(false);
    await loadPage(data.invoice.route, targetPage);
  }

  useEffect(() => {
    fetchSuppliers(session.access_token)
      .then((list) => setSupplierOpts(Array.from(new Set(list.map((s) => s.name).filter(Boolean))).sort()))
      .catch(() => setSupplierOpts([]));
    fetchPurchaseOrders(session.access_token)
      .then((list) => setPoOpts(Array.from(new Set(list.map((p) => p.po_number).filter(Boolean))).sort()))
      .catch(() => setPoOpts([]));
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

  if (!detail) return <div className="notice">{msg?.text ?? "Đang tải chứng từ..."}</div>;

  const inv = detail.invoice;
  const evJson = inv.evidence_json ?? {};
  const origJson = inv.original_extracted_json ?? {};
  const matchLines = inv.match_json?.lines ?? [];
  const warnCodes = visibleWarningCodes(inv.reason_codes);
  const locked = inv.status === "draft_created";
  const pageCount = inv.page_count ?? 1;
  const hasPoWarn = inv.match_status === "exception" || inv.match_status === "po_not_found" || inv.match_status === "missing_po";
  const bannerText = hasPoWarn ? (MATCH_VI[inv.match_status] ?? inv.match_status) : warnCodes.length > 0 ? translateReason(warnCodes[0]) : "";
  const scale = inv.preview_scale ?? 1.0;

  const boxes: Array<{ key: string; x: number; y: number; w: number; h: number }> = [];
  for (const f of FIELDS) {
    const ind = evJson[f.key];
    const ext = (inv.extracted_json ?? {})[f.key] as { evidence?: { page?: number | null; polygon?: number[][] | null } } | undefined;
    const poly = ind?.polygon ?? ext?.evidence?.polygon;
    const pno = ind?.page ?? ext?.evidence?.page ?? 1;
    if (poly && poly.length === 4 && pno === pageNum) {
      const xs = poly.map((p) => Number(p[0]));
      const ys = poly.map((p) => Number(p[1]));
      boxes.push({ key: f.key, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale });
    }
  }
  for (const [evKey, ind] of Object.entries(evJson)) {
    if (!evKey.startsWith("line.") || !ind.polygon || ind.polygon.length !== 4 || (ind.page ?? 1) !== pageNum) continue;
    const groupKey = evKey.split(".").slice(0, 2).join(".");
    const xs = ind.polygon.map((p) => Number(p[0]));
    const ys = ind.polygon.map((p) => Number(p[1]));
    boxes.push({ key: groupKey, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale });
  }
  const visibleBoxes = activeField ? boxes.filter((b) => b.key === activeField) : [];

  function buildPayload(): Record<string, string | null> {
    const out: Record<string, string | null> = {};
    for (const f of FIELDS) {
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

  async function handleDownloadSource() {
    const resp = await fetch(`/api/invoices/${inv.id}/file`, { headers: { Authorization: `Bearer ${session.access_token}` } });
    if (!resp.ok) return;
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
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
              <button className="btn btn-primary" disabled={busy || locked || inv.status === "approved"} onClick={() => void runAction(() => approveInvoice(session.access_token, inv.id, inv.version), "Đã duyệt hóa đơn.")}>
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
        <div className="ribbon-item"><span>NCC:</span><strong title={inv.seller_name ?? ""}>{inv.seller_name ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Số HĐ:</span><strong>{inv.invoice_number ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Ngày:</span><strong>{inv.invoice_date ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Tổng:</span><strong>{formatVnd(inv.total_amount)}</strong></div>
      </div>

      {showReject && !locked && (
        <div className="reject-bar">
          <label htmlFor="rej-reason" style={{ fontWeight: 600, color: "#b91c1c" }}>Lý do từ chối:</label>
          <input id="rej-reason" value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} placeholder="Ghi rõ lý do từ chối hóa đơn..." />
          <button className="btn btn-sm btn-quiet" disabled={busy || rejectReason.trim().length < 3} onClick={() => void runAction(async () => { await rejectInvoice(session.access_token, inv.id, inv.version, rejectReason.trim()); setShowReject(false); }, "Đã từ chối hóa đơn.")}>
            Xác nhận từ chối
          </button>
        </div>
      )}

      {msg && <div className={`notice ${msg.kind === "err" ? "notice-err" : "notice-ok"}`}>{msg.text}</div>}

      <div className="review-grid">
        <div className="viewer-card">
          <div className="viewer-toolbar">
            <div className="viewer-ctrl">
              <button className="vbtn" aria-label="Trang trước" disabled={pageNum <= 1 || xmlText !== null} onClick={() => { const p = pageNum - 1; setPageNum(p); void loadPage(inv.route, p); }}>&lsaquo;</button>
              <span style={{ fontVariantNumeric: "tabular-nums" }}>{pageNum} / {pageCount}</span>
              <button className="vbtn" aria-label="Trang sau" disabled={pageNum >= pageCount || xmlText !== null} onClick={() => { const p = pageNum + 1; setPageNum(p); void loadPage(inv.route, p); }}>&rsaquo;</button>
            </div>
            <div className="viewer-ctrl">
              <button className="vbtn" aria-label="Thu nhỏ" onClick={() => setZoom((z) => Math.max(60, z - 20))}>&minus;</button>
              <span className="zoom-pill">{zoom}%</span>
              <button className="vbtn" aria-label="Phóng to" onClick={() => setZoom((z) => Math.min(180, z + 20))}>+</button>
              <button className="vbtn" aria-label="Vừa khung" onClick={() => setZoom(100)}>1:1</button>
            </div>
            <div className="viewer-ctrl">
              <button className="vbtn" aria-label="Tải chứng từ gốc" onClick={() => void handleDownloadSource()}>&#8595;</button>
              <button className="vbtn" aria-label="In chứng từ" onClick={() => window.print()}>&#9113;</button>
            </div>
          </div>

          {xmlText !== null ? (
            <pre className="xml-pre">{xmlText}</pre>
          ) : previewUrl ? (
            <div className="viewer-stage">
              <div className="doc-sheet" style={{ width: `${zoom}%` }}>
                <img src={previewUrl} alt={inv.filename} onLoad={(e) => setImgSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} style={{ width: "100%", height: "auto", display: "block" }} />
                {imgSize.w > 0 && visibleBoxes.length > 0 && (
                  <svg viewBox={`0 0 ${imgSize.w} ${imgSize.h}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}>
                    {visibleBoxes.map((b, i) => (
                      <rect key={`${b.key}-${i}`} x={b.x} y={b.y} width={Math.max(8, b.w)} height={Math.max(8, b.h)} fill="rgba(30, 58, 95, 0.14)" stroke="#1e3a5f" strokeWidth={3.5} rx="3" />
                    ))}
                  </svg>
                )}
              </div>
            </div>
          ) : (
            <div style={{ padding: 28, color: "#64748b" }}>Đang tải bản xem trước chứng từ...</div>
          )}
        </div>

        <div className="panel">
          <div className="tabs-bar" role="tablist">
            <button role="tab" aria-selected={tab === "info"} className={`tab-btn ${tab === "info" ? "active" : ""}`} onClick={() => setTab("info")}>Thông tin hóa đơn</button>
            <button role="tab" aria-selected={tab === "po"} className={`tab-btn ${tab === "po" ? "active" : ""}`} onClick={() => setTab("po")}>Đối soát PO</button>
            <button role="tab" aria-selected={tab === "history"} className={`tab-btn ${tab === "history" ? "active" : ""}`} onClick={() => setTab("history")}>Lịch sử ({detail.audit_events.length})</button>
          </div>

          {tab === "info" && (
            <div className="tab-body">
              <div className="form-grid">
                {FIELDS.map((f) => {
                  const orig = origJson[f.key]?.normalized;
                  const origStr = orig == null ? "" : String(orig);
                  const curStr = draft[f.key] ?? "";
                  const curCompare = MONEY_KEYS.has(f.key) ? stripAmountFormatting(curStr) : curStr;
                  const changed = origStr !== "" && !valuesEqual(origStr, curCompare);
                  const unverified = evJson[f.key]?.status === "unverified";
                  return (
                    <div className={`form-row${f.full ? " form-row-full" : ""}`} key={f.key}>
                      <div className="form-label-head">
                        <label htmlFor={`fld-${f.key}`}>{f.label}{f.required && <span className="req-star">*</span>}</label>
                        {unverified && <span className="label-flag">Chưa đối chiếu</span>}
                      </div>
                      <input
                        id={`fld-${f.key}`}
                        list={f.key === "seller_name" ? "vp-supplier-list" : f.key === "po_reference" ? "vp-po-list" : undefined}
                        className={unverified ? "input-warn" : undefined}
                        disabled={locked}
                        value={curStr}
                        onFocus={() => setActiveField(f.key)}
                        onBlur={() => setActiveField((cur) => (cur === f.key ? null : cur))}
                        onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                      />
                      {changed && <div className="form-note-warn">Giá trị ban đầu: {MONEY_KEYS.has(f.key) ? formatAmountInput(origStr) : origStr}</div>}
                    </div>
                  );
                })}
                <datalist id="vp-supplier-list">{supplierOpts.map((s) => <option key={s} value={s} />)}</datalist>
                <datalist id="vp-po-list">{poOpts.map((p) => <option key={p} value={p} />)}</datalist>
                <div className="form-row form-row-full">
                  <div className="form-label-head"><label htmlFor="fld-reason">Ghi chú chỉnh sửa</label></div>
                  <input id="fld-reason" disabled={locked} value={reason} placeholder="Nhập lý do khi lưu bản nháp..." onChange={(e) => setReason(e.target.value)} />
                </div>
              </div>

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
                  <button className="btn-link" onClick={() => setTab("po")}>Xem đối soát</button>
                </div>
              )}

              <div className="totals-box">
                <div className="total-line"><span>Cộng tiền hàng (chưa thuế)</span><span>{formatVnd(stripAmountFormatting(draft.subtotal_amount ?? ""))}</span></div>
                <div className="total-line"><span>Thuế GTGT</span><span>{formatVnd(stripAmountFormatting(draft.total_tax_amount ?? ""))}</span></div>
                <div className="total-line total-grand"><span>Tổng tiền thanh toán</span><span>{formatVnd(stripAmountFormatting(draft.total_amount ?? ""))}</span></div>
              </div>

              <div className="sub-actions">
                <span style={{ fontSize: 12, color: "#64748b" }}>
                  {inv.erp_draft_id ? `Nháp ERPNext: ${inv.erp_draft_id}` : `Phiên bản v${inv.version}${linesDirty ? " (chưa lưu dòng hàng)" : ""}`}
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
              matchLines={matchLines}
              warnCodes={warnCodes}
              locked={locked}
              busy={busy}
              onRematch={(poRef) => void runAction(async () => { const r = await rematchInvoice(session.access_token, inv.id, inv.version, poRef); return `Đã đối soát lại: ${MATCH_VI[r.match_status] ?? r.match_status}`; }, "Đã đối soát lại.")}
            />
          )}

          {tab === "history" && (
            <div className="tab-body">
              <ul className="audit-list">
                {detail.audit_events.map((ev) => (
                  <li key={ev.id}>
                    <strong>{ev.action}</strong> — {ev.actor} <span style={{ color: "#64748b" }}>({ev.created_at})</span>
                    {ev.reason ? <div>{ev.reason}</div> : null}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>

      <div className="status-footer">
        <span>{inv.erp_draft_id ? `Đã lưu nháp ERPNext ${inv.erp_draft_id}` : `Trạng thái: ${STATUS_VI[inv.status] ?? inv.status}`}</span>
        <span>{lastEvent ? `Cập nhật lúc ${lastEvent.created_at}` : ""}</span>
      </div>
    </section>
  );
}
