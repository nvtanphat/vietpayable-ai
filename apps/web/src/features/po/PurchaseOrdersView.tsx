import React, { useEffect, useState } from "react";
import { PurchaseOrderRow, fetchPurchaseOrders, formatVnd } from "../../api";

interface Props {
  token: string;
}

export function PurchaseOrdersView({ token }: Props) {
  const [rows, setRows] = useState<PurchaseOrderRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    fetchPurchaseOrders(token)
      .then((d) => { setRows(d); setErr(null); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Không tải được đơn mua hàng"))
      .finally(() => setLoading(false));
  }, [token]);

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Đơn mua hàng</h1>
          <p className="page-hint">Dữ liệu PO gốc lưu trong PostgreSQL phục vụ đối soát ba chiều (Hóa đơn – PO – Phiếu nhập kho).</p>
        </div>
      </div>
      {err && <div className="notice notice-err">{err}</div>}
      <div className="panel">
        <div className="table-scroll">
          <table className="ledger-table">
            <thead>
              <tr>
                <th>Số PO</th>
                <th>Mã dòng</th>
                <th>Nhà cung cấp / MST</th>
                <th>Mã hàng</th>
                <th>ĐVT</th>
                <th className="num">SL đặt</th>
                <th className="num">Đơn giá (₫)</th>
                <th className="num">Đã lập HĐ</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={8} style={{ textAlign: "center", padding: 30, color: "#64748b" }}>Đang tải đơn mua hàng...</td></tr>
              ) : rows.length === 0 ? (
                <tr><td colSpan={8} style={{ textAlign: "center", padding: 32, color: "#64748b" }}>Chưa có dữ liệu đơn mua hàng trong hệ thống.</td></tr>
              ) : rows.map((r) => (
                <tr key={r.id}>
                  <td><strong>{r.po_number}</strong></td>
                  <td>{r.po_line_id}</td>
                  <td>{r.supplier_name || "—"}<br /><span style={{ fontSize: 12, color: "#64748b", fontVariantNumeric: "tabular-nums" }}>{r.supplier_tax_id}</span></td>
                  <td>{r.sku}</td>
                  <td>{r.uom}</td>
                  <td className="num">{r.ordered_qty}</td>
                  <td className="num">{formatVnd(r.unit_price)}</td>
                  <td className="num">{r.already_billed_qty}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
