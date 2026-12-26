import { useEffect, useState } from "react";
import { OverviewSummary, fetchOverview, formatVnd } from "../../api";
import { MATCH_VI, STATUS_VI } from "../../labels";

interface Props {
  token: string;
  onOpenInvoice: (id: number) => void;
  onNavigate: (view: "invoices" | "pos" | "suppliers" | "audit") => void;
}

function statusTagClass(st: string): string {
  if (st === "approved" || st === "draft_created" || st === "ready_for_approval") return "status-tag tag-ok";
  if (st === "needs_review" || st === "queued") return "status-tag tag-warn";
  if (st === "rejected" || st === "failed") return "status-tag tag-err";
  return "status-tag tag-neutral";
}

export function OverviewScreen({ token, onOpenInvoice, onNavigate }: Props) {
  const [data, setData] = useState<OverviewSummary | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    fetchOverview(token)
      .then((d) => { setData(d); setErr(null); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Không tải được tổng quan"));
  }, [token]);

  if (err) return <div className="notice notice-err">{err}</div>;
  if (!data) return <div className="notice">Đang tải dữ liệu tổng quan từ hệ thống...</div>;

  const needReview = data.by_status.needs_review ?? 0;
  const ready = data.by_status.ready_for_approval ?? 0;
  const drafts = data.by_status.draft_created ?? 0;
  const matchErr = (data.by_match_status.exception ?? 0) + (data.by_match_status.po_not_found ?? 0);

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Tổng quan</h1>
          <p className="page-hint">Số liệu trực tiếp từ cơ sở dữ liệu PostgreSQL.</p>
        </div>
        <button className="btn btn-sm" onClick={() => onNavigate("invoices")}>Xem tất cả hóa đơn</button>
      </div>

      <div className="panel" style={{ marginBottom: 14 }}>
        <table className="ledger-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              <th className="num">Hóa đơn</th>
              <th className="num">Cần rà soát</th>
              <th className="num">Sẵn sàng duyệt</th>
              <th className="num">Đã tạo nháp ERP</th>
              <th className="num">Lệch đối soát</th>
              <th className="num">PO / Phiếu nhập</th>
              <th className="num">Giá trị chờ xử lý</th>
              <th className="num">Tổng giá trị HĐ</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="cell-primary">Hiện tại</td>
              <td className="num"><strong>{data.total_invoices}</strong></td>
              <td className="num">{needReview}</td>
              <td className="num">{ready}</td>
              <td className="num">{drafts}</td>
              <td className="num" style={{ color: matchErr > 0 ? "#b45309" : undefined }}>{matchErr}</td>
              <td className="num">{data.po_count} / {data.gr_count}</td>
              <td className="num">{formatVnd(data.pending_amount)}</td>
              <td className="num"><strong>{formatVnd(data.total_amount)}</strong></td>
            </tr>
          </tbody>
        </table>
      </div>

      <div className="overview-grid">
        <div className="panel">
          <div className="panel-head">
            <strong>Hóa đơn gần đây</strong>
            <button className="btn-link" style={{ fontSize: 12 }} onClick={() => onNavigate("invoices")}>Mở danh sách</button>
          </div>
          <div className="table-scroll">
            <table className="ledger-table">
              <thead>
                <tr><th>Chứng từ</th><th>Nhà cung cấp</th><th className="num">Tổng tiền</th><th>Đối soát</th><th>Trạng thái</th></tr>
              </thead>
              <tbody>
                {data.recent_invoices.length === 0 ? (
                  <tr><td colSpan={5} style={{ textAlign: "center", padding: 24, color: "#64748b" }}>Chưa có hóa đơn.</td></tr>
                ) : data.recent_invoices.map((r) => (
                  <tr key={r.id} style={{ cursor: "pointer" }} onClick={() => onOpenInvoice(r.id)}>
                    <td className="cell-primary">{r.document_id}</td>
                    <td><div className="cell-ellipsis" title={r.seller_name ?? ""}>{r.seller_name ?? "—"}</div></td>
                    <td className="num">{formatVnd(r.total_amount)}</td>
                    <td>{MATCH_VI[r.match_status] ?? r.match_status}</td>
                    <td><span className={statusTagClass(r.status)}>{STATUS_VI[r.status] ?? r.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head">
            <strong>Nhật ký gần nhất</strong>
            <button className="btn-link" style={{ fontSize: 12 }} onClick={() => onNavigate("audit")}>Xem toàn bộ</button>
          </div>
          <div style={{ padding: "6px 14px" }}>
            <ul className="audit-list">
              {data.recent_events.length === 0 ? (
                <li style={{ color: "#64748b" }}>Chưa có hoạt động nào.</li>
              ) : data.recent_events.map((ev) => (
                <li key={ev.id}>
                  <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                    <span>
                      <button className="btn-link" onClick={() => onOpenInvoice(ev.invoice_id)}>{ev.document_id}</button> — <strong>{ev.action}</strong>
                    </span>
                    <span className="cell-sub">{ev.actor}</span>
                  </div>
                  {ev.reason && <div className="cell-sub">{ev.reason}</div>}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
