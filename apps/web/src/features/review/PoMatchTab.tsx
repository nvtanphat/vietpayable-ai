import { useEffect, useState } from "react";
import { MatchLineDetail, PurchaseOrderRow, fetchPurchaseOrders, formatVnd } from "../../api";
import { MATCH_VI, translateReason } from "../../labels";

interface Props {
  token: string;
  sellerTaxId: string | null;
  currentPo: string | null;
  matchStatus: string;
  matchLines: MatchLineDetail[];
  warnCodes: string[];
  locked: boolean;
  busy: boolean;
  onRematch: (poReference: string | null) => void;
}

export function PoMatchTab({
  token,
  sellerTaxId,
  currentPo,
  matchStatus,
  matchLines,
  warnCodes,
  locked,
  busy,
  onRematch,
}: Props) {
  const [poOptions, setPoOptions] = useState<string[]>([]);
  const [selectedPo, setSelectedPo] = useState<string>(currentPo ?? "");

  useEffect(() => {
    setSelectedPo(currentPo ?? "");
  }, [currentPo]);

  useEffect(() => {
    fetchPurchaseOrders(token, "", sellerTaxId ?? "")
      .then((rows: PurchaseOrderRow[]) => {
        if (rows.length > 0) {
          setPoOptions(Array.from(new Set(rows.map((r) => r.po_number))).sort());
          return;
        }
        return fetchPurchaseOrders(token).then((all) => setPoOptions(Array.from(new Set(all.map((r) => r.po_number))).sort()));
      })
      .catch(() => setPoOptions([]));
  }, [token, sellerTaxId]);

  const choiceList = Array.from(new Set([...(currentPo ? [currentPo] : []), ...poOptions])).sort();

  return (
    <div className="tab-body">
      <div className="page-title-row" style={{ marginBottom: 12, justifyContent: "space-between" }}>
        <strong>Kết quả đối soát ba chiều</strong>
        <span className="state-dot">
          <span className={matchStatus === "matched" || matchStatus === "partial_receipt_ok" ? "dot dot-ok" : "dot dot-warn"} />
          {MATCH_VI[matchStatus] ?? matchStatus}
        </span>
      </div>

      {!locked && (
        <div className="rematch-bar">
          <label htmlFor="po-pick" style={{ fontSize: 12, fontWeight: 500, color: "var(--ink-2)" }}>Đơn mua hàng đối soát</label>
          <select id="po-pick" value={selectedPo} onChange={(e) => setSelectedPo(e.target.value)}>
            <option value="">Không gắn PO</option>
            {choiceList.map((po) => <option key={po} value={po}>{po}</option>)}
          </select>
          <button type="button" className="btn btn-sm btn-outline-accent" disabled={busy} onClick={() => onRematch(selectedPo || null)}>
            Đối soát lại
          </button>
        </div>
      )}

      <div className="table-scroll" style={{ border: "1px solid var(--border)", borderRadius: 5 }}>
        <table className="ledger-table">
          <thead>
            <tr><th>Dòng</th><th>Mã hàng</th><th className="num">SL đủ ĐK</th><th className="num">SL HĐ</th><th className="num">Lệch SL</th><th className="num">Lệch giá</th><th>Kết quả</th></tr>
          </thead>
          <tbody>
            {matchLines.length === 0 ? (
              <tr><td colSpan={7} style={{ textAlign: "center", padding: 20, color: "var(--muted)" }}>Chưa có dữ liệu đối soát đơn mua hàng cho hóa đơn này.</td></tr>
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
        <div style={{ marginTop: 14 }}>
          <div className="cell-sub" style={{ fontWeight: 600, marginBottom: 6 }}>Ghi nhận kiểm soát</div>
          <ul className="audit-list">
            {warnCodes.map((c) => <li key={c} title={c}>{translateReason(c)}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
