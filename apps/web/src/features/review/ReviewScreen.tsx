import React, { useEffect, useState } from "react";
import {
  AuthSession,
  InvoiceDetail,
  approveInvoice,
  createErpDraft,
  downloadExport,
  fetchInvoiceDetail,
  formatVnd,
  rejectInvoice,
  saveCorrections,
} from "../../api";
import { MATCH_VI, STATUS_VI, prettyFormatXml, translateReason, valuesEqual, visibleWarningCodes } from "../../labels";

interface Props {
  session: AuthSession;
  invoiceId: number;
  onBack: () => void;
}

const FIELDS: Array<{ key: string; label: string; required?: boolean }> = [
  { key: "seller_tax_id", label: "Mã số thuế", required: true },
  { key: "invoice_date", label: "Ngày lập", required: true },
  { key: "invoice_number", label: "Số hóa đơn", required: true },
  { key: "seller_name", label: "Nhà cung cấp", required: true },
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

function evidenceDot(st: string | undefined): { cls: string; title: string } | null {
  if (st === "verified_spatial") return { cls: "dot dot-ok", title: "Đã đối chiếu vị trí trên chứng từ gốc" };
  if (st === "verified_xml") return { cls: "dot dot-ok", title: "Đã đối chiếu đường dẫn XML gốc" };
  if (st === "unverified") return { cls: "dot dot-warn", title: "Chưa tìm thấy bằng chứng khớp trên chứng từ gốc" };
  return null;
}

export function ReviewScreen({ session, invoiceId, onBack }: Props) {
  const [detail, setDetail] = useState<InvoiceDetail | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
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

  if (!detail) return <div className="notice">{msg?.text ?? "Đang tải chứng từ..."}</div>;

  const inv = detail.invoice;
  const evJson = inv.evidence_json ?? {};
  const origJson = inv.original_extracted_json ?? {};
  const lineItems = inv.extracted_json?.line_items ?? [];
  const matchLines = inv.match_json?.lines ?? [];
  const warnCodes = visibleWarningCodes(inv.reason_codes);
  const locked = inv.status === "draft_created";
  const pageCount = inv.page_count ?? 1;
  const hasPoWarn = inv.match_status === "exception" || inv.match_status === "po_not_found" || inv.match_status === "missing_po";
  const bannerText = hasPoWarn
    ? (MATCH_VI[inv.match_status] ?? inv.match_status)
    : warnCodes.length > 0
      ? translateReason(warnCodes[0])
      : "";

  const boxes = FIELDS.map((f) => {
    const ind = evJson[f.key];
    const ext = (inv.extracted_json ?? {})[f.key] as { evidence?: { page?: number | null; polygon?: number[][] | null } } | undefined;
    const poly = ind?.polygon ?? ext?.evidence?.polygon;
    const pno = ind?.page ?? ext?.evidence?.page ?? 1;
    if (!poly || poly.length !== 4 || pno !== pageNum) return null;
    const xs = poly.map((p) => Number(p[0]));
    const ys = poly.map((p) => Number(p[1]));
    const scale = inv.preview_scale ?? 1.0;
    return { key: f.key, label: f.label, x: Math.min(...xs) * scale, y: Math.min(...ys) * scale, w: (Math.max(...xs) - Math.min(...xs)) * scale, h: (Math.max(...ys) - Math.min(...ys)) * scale };
  }).filter((b): b is { key: string; label: string; x: number; y: number; w: number; h: number } => b !== null);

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
          <button className="btn" disabled={busy || locked || reason.trim().length < 3} onClick={() => void runAction(() => saveCorrections(session.access_token, inv.id, inv.version, reason.trim(), draft), "Đã lưu bản nháp")}>
            Lưu nháp
          </button>
          {session.role === "approver" && (
            <>
              <button className="btn btn-quiet" disabled={busy || locked} onClick={() => setShowReject((v) => !v)}>Từ chối</button>
              <button className="btn btn-primary" disabled={busy || locked || inv.status === "approved"} onClick={() => void runAction(() => approveInvoice(session.access_token, inv.id, inv.version), "Đã duyệt hóa đơn.")}>
                Duyệt hóa đơn
              </button>
              {inv.status === "approved" && (
                <button className="btn btn-outline-forest" disabled={busy} onClick={() => void runAction(async () => { const r = await createErpDraft(session.access_token, inv.id); return `Đã tạo nháp ERPNext: ${r.erp_draft_id}`; }, "Đã tạo nháp ERPNext.")}>
                  Tạo nháp ERPNext
                </button>
              )}
            </>
          )}
        </div>
      </div>

      <div className="summary-ribbon">
        <div className="ribbon-item"><span>Nhà cung cấp:</span><strong>{inv.seller_name ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Số hóa đơn:</span><strong>{inv.invoice_number ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Ngày lập:</span><strong>{inv.invoice_date ?? "—"}</strong></div>
        <div className="ribbon-item"><span>Tổng tiền:</span><strong>{formatVnd(inv.total_amount)}</strong></div>
      </div>

      {showReject && !locked && (
        <div className="reject-bar">
          <label htmlFor="rej-reason" style={{ fontWeight: 600, color: "#9c2b2c" }}>Lý do từ chối:</label>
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
                {imgSize.w > 0 && boxes.length > 0 && (
                  <svg viewBox={`0 0 ${imgSize.w} ${imgSize.h}`} style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}>
                    {boxes.map((b) => {
                      const active = activeField === b.key;
                      return (
                        <g key={b.key}>
                          <rect x={b.x} y={b.y} width={Math.max(6, b.w)} height={Math.max(6, b.h)} fill={active ? "rgba(31, 110, 67, 0.22)" : "rgba(31, 110, 67, 0.08)"} stroke={active ? "#1f6e43" : "rgba(31, 110, 67, 0.5)"} strokeWidth={active ? 3 : 1.5} rx="2" />
                          {active && (
                            <g transform={`translate(${Math.min(imgSize.w - 130, b.x + b.w + 8)}, ${Math.max(4, b.y - 2)})`}>
                              <rect x="0" y="0" width="118" height="22" rx="3" fill="#1f6e43" />
                              <text x="8" y="15" fontSize="11.5" fontWeight="600" fill="#ffffff">{b.label}</text>
                            </g>
                          )}
                        </g>
                      );
                    })}
                  </svg>
                )}
              </div>
            </div>
          ) : (
            <div style={{ padding: 28, color: "#5a6460" }}>Đang tải bản xem trước chứng từ...</div>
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
                  const evDot = evidenceDot(evJson[f.key]?.status);
                  const orig = origJson[f.key]?.normalized;
                  const origStr = orig == null ? "" : String(orig);
                  const curStr = draft[f.key] ?? "";
                  const changed = origStr !== "" && !valuesEqual(origStr, curStr);
                  const unverified = evJson[f.key]?.status === "unverified";
                  return (
                    <div className="form-row" key={f.key}>
                      <div className="form-label-head">
                        <label htmlFor={`fld-${f.key}`}>
                          {f.label}{f.required && <span className="req-star">*</span>}
                          {evDot && <span className={evDot.cls} title={evDot.title} />}
                        </label>
                      </div>
                      <input
                        id={`fld-${f.key}`}
                        disabled={locked}
                        value={curStr}
                        onFocus={() => setActiveField(f.key)}
                        onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
                      />
                      {unverified && <div className="form-note-warn">Chưa đối chiếu được trên chứng từ gốc</div>}
                      {changed && <div className="form-note-warn">Giá trị ban đầu: {origStr}</div>}
                    </div>
                  );
                })}
                <div className="form-row">
                  <div className="form-label-head"><label htmlFor="fld-reason">Ghi chú chỉnh sửa</label></div>
                  <input id="fld-reason" disabled={locked} value={reason} placeholder="Nhập lý do khi lưu bản nháp..." onChange={(e) => setReason(e.target.value)} />
                </div>
              </div>

              <h3 className="section-sub">Hàng hóa, dịch vụ ({lineItems.length})</h3>
              <div className="table-scroll" style={{ border: "1px solid #d7d5cc", borderRadius: 3 }}>
                <table className="ledger-table">
                  <thead>
                    <tr>
                      <th>STT</th>
                      <th>Tên hàng hóa</th>
                      <th>ĐVT</th>
                      <th className="num">SL</th>
                      <th className="num">Đơn giá (₫)</th>
                      <th className="num">Thuế</th>
                      <th className="num">Thành tiền (₫)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {lineItems.length === 0 ? (
                      <tr><td colSpan={7} style={{ textAlign: "center", padding: 18, color: "#5a6460" }}>Chưa có dòng hàng hóa.</td></tr>
                    ) : lineItems.map((ln, i) => (
                      <tr key={i}>
                        <td style={{ fontVariantNumeric: "tabular-nums" }}>{String(ln.row_id ?? i + 1)}</td>
                        <td>
                          <div>{String(ln.description?.normalized ?? "—")}</div>
                          {ln.sku?.normalized ? <div className="cell-sub">{String(ln.sku.normalized)}</div> : null}
                        </td>
                        <td>{String(ln.uom?.normalized ?? "—")}</td>
                        <td className="num">{String(ln.quantity?.normalized ?? "—")}</td>
                        <td className="num">{formatVnd(ln.unit_price?.normalized)}</td>
                        <td className="num">{ln.vat_rate?.normalized != null ? `${Math.round(Number(ln.vat_rate.normalized) * 100)}%` : "—"}</td>
                        <td className="num">{formatVnd(ln.line_amount?.normalized)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {bannerText && (
                <div className="warn-banner">
                  <span>{bannerText}</span>
                  <button className="btn-link" onClick={() => setTab("po")}>Xem đối soát</button>
                </div>
              )}

              <div className="totals-box">
                <div className="total-line"><span>Cộng tiền hàng (chưa thuế)</span><span>{formatVnd(inv.subtotal_amount)}</span></div>
                <div className="total-line"><span>Thuế GTGT</span><span>{formatVnd(inv.total_tax_amount)}</span></div>
                <div className="total-line total-grand"><span>Tổng tiền thanh toán</span><span>{formatVnd(inv.total_amount)}</span></div>
              </div>

              <div className="sub-actions">
                <span style={{ fontSize: 12, color: "#5a6460" }}>
                  {inv.erp_draft_id ? `Nháp ERPNext: ${inv.erp_draft_id}` : `Phiên bản v${inv.version}`}
                </span>
                <div className="btn-group">
                  <button className="btn btn-sm" onClick={() => downloadExport(session.access_token, inv.id, "json", inv.document_id)}>Xuất JSON</button>
                  <button className="btn btn-sm" onClick={() => downloadExport(session.access_token, inv.id, "xlsx", inv.document_id)}>Xuất Excel</button>
                </div>
              </div>
            </div>
          )}

          {tab === "po" && (
            <div className="tab-body">
              <div className="page-title-row" style={{ marginBottom: 10 }}>
                <strong>Kết quả đối soát ba chiều</strong>
                <span className="state-dot">
                  <span className={inv.match_status === "matched" || inv.match_status === "partial_receipt_ok" ? "dot dot-ok" : "dot dot-warn"} />
                  {MATCH_VI[inv.match_status] ?? inv.match_status}
                </span>
              </div>
              <div className="table-scroll" style={{ border: "1px solid #d7d5cc", borderRadius: 3 }}>
                <table className="ledger-table">
                  <thead>
                    <tr><th>Dòng</th><th>Mã hàng</th><th className="num">SL đủ ĐK</th><th className="num">SL HĐ</th><th className="num">Lệch SL</th><th className="num">Lệch giá</th><th>Kết quả</th></tr>
                  </thead>
                  <tbody>
                    {matchLines.length === 0 ? (
                      <tr><td colSpan={7} style={{ textAlign: "center", padding: 20, color: "#5a6460" }}>Chưa có dữ liệu đối soát đơn mua hàng cho hóa đơn này.</td></tr>
                    ) : matchLines.map((ml, i) => (
                      <tr key={i}>
                        <td>{ml.invoice_line_id}</td>
                        <td>{ml.matched_sku ?? "—"}</td>
                        <td className="num">{ml.eligible_qty}</td>
                        <td className="num">{ml.billed_qty}</td>
                        <td className="num">{ml.qty_variance}</td>
                        <td className="num">{formatVnd(ml.price_variance)}</td>
                        <td title={ml.reason_codes.join(", ")}>{ml.reason_codes.map(translateReason).join("; ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {warnCodes.length > 0 && (
                <div style={{ marginTop: 12 }}>
                  <div className="cell-sub" style={{ fontWeight: 600, marginBottom: 6 }}>Ghi nhận kiểm soát</div>
                  <ul className="audit-list">
                    {warnCodes.map((c) => <li key={c} title={c}>{translateReason(c)}</li>)}
                  </ul>
                </div>
              )}
            </div>
          )}

          {tab === "history" && (
            <div className="tab-body">
              <ul className="audit-list">
                {detail.audit_events.map((ev) => (
                  <li key={ev.id}>
                    <strong>{ev.action}</strong> — {ev.actor} <span style={{ color: "#5a6460" }}>({ev.created_at})</span>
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
