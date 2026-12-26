import { useEffect, useState } from "react";
import { GoodsReceiptRow, PurchaseOrderRow, fetchGoodsReceipts, fetchPurchaseOrders, formatVnd } from "../../api";

interface Props {
  token: string;
}

export function PurchaseOrdersView({ token }: Props) {
  const [tab, setTab] = useState<"po" | "gr">("po");
  const [search, setSearch] = useState("");
  const [poRows, setPoRows] = useState<PurchaseOrderRow[]>([]);
  const [grRows, setGrRows] = useState<GoodsReceiptRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  function loadAll(q: string) {
    setLoading(true);
    setErr(null);
    Promise.all([fetchPurchaseOrders(token, q), fetchGoodsReceipts(token, q)])
      .then(([pList, gList]) => { setPoRows(pList); setGrRows(gList); })
      .catch((e) => setErr(e instanceof Error ? e.message : "Không tải được dữ liệu mua hàng"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    loadAll("");
  }, [token]);

  const load = (_tab: "po" | "gr", q: string) => loadAll(q);

  return (
    <section>
      <div className="page-head">
        <div>
          <h1 className="page-title">Đơn mua hàng &amp; Phiếu nhập kho</h1>
          <p className="page-hint">Dữ liệu gốc trong PostgreSQL phục vụ đối soát ba chiều (Hóa đơn – PO – Phiếu nhập kho).</p>
        </div>
      </div>

      <div className="view-tabs" role="tablist">
        <button role="tab" aria-selected={tab === "po"} className={`view-tab ${tab === "po" ? "active" : ""}`} onClick={() => setTab("po")}>
          Đơn mua hàng <span className="tab-count">({poRows.length})</span>
        </button>
        <button role="tab" aria-selected={tab === "gr"} className={`view-tab ${tab === "gr" ? "active" : ""}`} onClick={() => setTab("gr")}>
          Phiếu nhập kho <span className="tab-count">({grRows.length})</span>
        </button>
      </div>

      {err && <div className="notice notice-err">{err}</div>}

      <div className="panel">
        <div className="filter-bar">
          <input
            type="search"
            aria-label="Tìm kiếm chứng từ mua hàng"
            placeholder={tab === "po" ? "Tìm số PO, nhà cung cấp, MST, mã hàng..." : "Tìm số phiếu nhập, số PO, mã hàng..."}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") load(tab, search); }}
          />
          <button className="btn btn-sm" onClick={() => load(tab, search)}>Tìm</button>
          {search && (
            <button className="btn-link" style={{ fontSize: 12.5 }} onClick={() => { setSearch(""); load(tab, ""); }}>Xóa lọc</button>
          )}
        </div>

        <div className="table-scroll">
          {tab === "po" ? (
            <table className="ledger-table">
              <thead>
                <tr>
                  <th>Số PO</th>
                  <th>Mã dòng</th>
                  <th>Nhà cung cấp</th>
                  <th>Mã hàng</th>
                  <th>ĐVT</th>
                  <th className="num">SL đặt</th>
                  <th className="num">Đơn giá</th>
                  <th className="num">Đã lập HĐ</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan={8} style={{ textAlign: "center", padding: 30, color: "var(--muted)" }}>Đang tải đơn mua hàng...</td></tr>
                ) : poRows.length === 0 ? (
                  <tr><td colSpan={8} style={{ textAlign: "center", padding: 32, color: "var(--muted)" }}>Chưa có dữ liệu đơn mua hàng phù hợp.</td></tr>
                ) : poRows.map((r) => (
                  <tr key={r.id}>
                    <td className="cell-primary">{r.po_number}</td>
                    <td>{r.po_line_id}</td>
                    <td>
                      <div className="cell-ellipsis" title={r.supplier_name}>{r.supplier_name || "—"}</div>
                      <div className="cell-sub" style={{ fontVariantNumeric: "tabular-nums" }}>{r.supplier_tax_id}</div>
                    </td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.sku}</td>
                    <td>{r.uom}</td>
                    <td className="num">{r.ordered_qty}</td>
                    <td className="num">{formatVnd(r.unit_price)}</td>
                    <td className="num">{r.already_billed_qty}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="ledger-table">
              <thead>
                <tr>
                  <th>Số phiếu nhập</th>
                  <th>Số PO</th>
                  <th>Mã dòng PO</th>
                  <th>Mã hàng</th>
                  <th>ĐVT</th>
                  <th className="num">SL đã nhận</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr><td colSpan={6} style={{ textAlign: "center", padding: 30, color: "var(--muted)" }}>Đang tải phiếu nhập kho...</td></tr>
                ) : grRows.length === 0 ? (
                  <tr><td colSpan={6} style={{ textAlign: "center", padding: 32, color: "var(--muted)" }}>Chưa có dữ liệu phiếu nhập kho phù hợp.</td></tr>
                ) : grRows.map((r) => (
                  <tr key={r.id}>
                    <td className="cell-primary">{r.gr_number}</td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.po_number}</td>
                    <td>{r.po_line_id}</td>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{r.sku}</td>
                    <td>{r.uom}</td>
                    <td className="num">{r.received_qty}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </section>
  );
}
