import { useEffect, useState } from "react";
import { SupplierRow, fetchSuppliers, formatVnd } from "../../api";

interface Props {
  token: string;
}

export function SuppliersView({ token }: Props) {
  const [rows, setRows] = useState<SupplierRow[]>([]);
  const [q, setQ] = useState("");
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  function load(search: string) {
    setLoading(true);
    fetchSuppliers(token, search)
      .then((d) => { setRows(d); setErr(null); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Không tải được nhà cung cấp"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load("");
  }, [token]);

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Nhà cung cấp</h1>
          <p className="page-hint">Tổng hợp trực tiếp từ đơn mua hàng và hóa đơn trong PostgreSQL.</p>
        </div>
      </div>
      {err && <div className="notice notice-err">{err}</div>}
      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Tìm nhà cung cấp"
            placeholder="Tìm theo tên nhà cung cấp hoặc mã số thuế..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") load(q); }}
          />
          <button className="btn btn-sm" onClick={() => load(q)}>Tìm</button>
          {q && <button className="btn-link" style={{ fontSize: 12.5 }} onClick={() => { setQ(""); load(""); }}>Xóa lọc</button>}
        </div>
        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Mã số thuế</th>
                <th>Tên nhà cung cấp</th>
                <th className="num">Số PO</th>
                <th className="num">Số hóa đơn</th>
                <th className="num">Tổng giá trị hóa đơn</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={5} style={{ textAlign: "center", padding: 28, color: "var(--muted)" }}>Đang tải...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={5} style={{ textAlign: "center", padding: 32, color: "var(--muted)" }}>Chưa có dữ liệu nhà cung cấp.</td></tr>
              ) : rows.map((r) => (
                <tr key={r.tax_id}>
                  <td className="cell-primary">{r.tax_id}</td>
                  <td>{r.name || "—"}</td>
                  <td className="num">{r.po_count}</td>
                  <td className="num">{r.invoice_count}</td>
                  <td className="num">{formatVnd(r.total_invoiced)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
