import { useEffect, useState } from "react";
import { GlobalAuditRow, fetchAuditLogs } from "../../api";

interface Props {
  token: string;
  onOpenInvoice: (id: number) => void;
}

const ACTION_VI: Record<string, string> = {
  uploaded: "Tải lên",
  extracted: "Trích xuất",
  user_corrected: "Chỉnh sửa",
  rematched: "Đối soát lại",
  approved: "Duyệt hóa đơn",
  rejected: "Từ chối",
  retried: "Xử lý lại",
  erp_draft_created: "Tạo nháp ERPNext",
};

export function AuditLogsView({ token, onOpenInvoice }: Props) {
  const [rows, setRows] = useState<GlobalAuditRow[]>([]);
  const [q, setQ] = useState("");
  const [action, setAction] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  function load(search: string, act: string) {
    setLoading(true);
    fetchAuditLogs(token, search, act)
      .then((d) => { setRows(d); setErr(null); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Không tải được nhật ký"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load("", "");
  }, [token]);

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Nhật ký</h1>
          <p className="page-hint">Lịch sử thao tác bất biến trên toàn bộ chứng từ.</p>
        </div>
      </div>
      {err && <div className="notice notice-err">{err}</div>}
      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Tìm nhật ký"
            placeholder="Tìm theo mã chứng từ, người thực hiện, lý do..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") load(q, action); }}
          />
          <select aria-label="Lọc hành động" value={action} onChange={(e) => { setAction(e.target.value); load(q, e.target.value); }}>
            <option value="">Tất cả thao tác</option>
            {Object.entries(ACTION_VI).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button className="btn btn-sm" onClick={() => load(q, action)}>Tìm</button>
          {(q || action) && <button className="btn-link" style={{ fontSize: 12.5 }} onClick={() => { setQ(""); setAction(""); load("", ""); }}>Xóa lọc</button>}
        </div>
        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Thời gian</th>
                <th>Chứng từ</th>
                <th>Thao tác</th>
                <th>Người thực hiện</th>
                <th>Ghi chú</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={5} style={{ textAlign: "center", padding: 28, color: "#64748b" }}>Đang tải...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={5} style={{ textAlign: "center", padding: 32, color: "#64748b" }}>Chưa có bản ghi nhật ký phù hợp.</td></tr>
              ) : rows.map((r) => (
                <tr key={r.id}>
                  <td style={{ whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" }}>{r.created_at}</td>
                  <td><button className="btn-link" onClick={() => onOpenInvoice(r.invoice_id)}>{r.document_id}</button></td>
                  <td>{ACTION_VI[r.action] ?? r.action}</td>
                  <td>{r.actor}</td>
                  <td>{r.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
