import { LineItemEdit } from "../../api";
import {
  calcInvoiceSumsExact,
  decMul,
  decNormalizeRate,
  decOrZero,
  decRoundHalfUpInt,
  formatBigIntGrouped,
  nextNumericRowId,
} from "../../decimal";

interface Props {
  items: LineItemEdit[];
  locked: boolean;
  activeLineKey: string | null;
  subtotalRaw: string;
  taxRaw: string;
  totalRaw: string;
  onChange: (next: LineItemEdit[]) => void;
  onSelectLine: (rowId: string) => void;
  onRecalcTotals: (subtotal: string, tax: string, total: string) => void;
}

function vatOptionValue(raw: string): string {
  const rate = decNormalizeRate(raw);
  const pct = decRoundHalfUpInt(decMul(rate, { scaled: 100n, scale: 0 }));
  if (pct === 0n || pct === 5n || pct === 8n || pct === 10n) {
    return pct === 0n ? "0" : pct === 10n ? "0.1" : `0.0${pct}`;
  }
  return raw || "0";
}

export function LineItemsEditor({
  items,
  locked,
  activeLineKey,
  subtotalRaw,
  taxRaw,
  totalRaw,
  onChange,
  onSelectLine,
  onRecalcTotals,
}: Props) {
  const sums = calcInvoiceSumsExact(items);
  const invSub = decRoundHalfUpInt(decOrZero(subtotalRaw, true));
  const invTax = decRoundHalfUpInt(decOrZero(taxRaw, true));
  const invTot = decRoundHalfUpInt(decOrZero(totalRaw, true));
  const diff = invTot - sums.total;
  const isBalanced = diff === 0n && invSub === sums.subtotal && invTax === sums.tax;

  function patchRow(idx: number, patch: Partial<LineItemEdit>) {
    const next = items.map((row, i) => {
      if (i !== idx) return row;
      const merged = { ...row, ...patch };
      if (("quantity" in patch || "unit_price" in patch) && !("line_amount" in patch)) {
        const qty = decOrZero(merged.quantity, false);
        const price = decOrZero(merged.unit_price, true);
        const amt = decRoundHalfUpInt(decMul(qty, price));
        if (amt >= 0n) merged.line_amount = amt.toString();
      }
      return merged;
    });
    onChange(next);
  }

  function addRow() {
    const nextId = nextNumericRowId(items);
    onChange([
      ...items,
      { row_id: nextId, sku: "", description: "", uom: "", quantity: "1", unit_price: "0", line_amount: "0", vat_rate: "0.08" },
    ]);
  }

  function removeRow(idx: number) {
    onChange(items.filter((_, i) => i !== idx));
  }

  return (
    <div>
      <div className="line-head">
        <h3 className="section-sub" style={{ margin: 0 }}>Hàng hóa, dịch vụ ({items.length})</h3>
        {!locked && items.length > 0 && (
          <button
            type="button"
            className="btn-link"
            style={{ fontSize: 12 }}
            onClick={() => onRecalcTotals(sums.subtotal.toString(), sums.tax.toString(), sums.total.toString())}
          >
            Tính lại tổng
          </button>
        )}
      </div>

      <div className="table-scroll" style={{ border: "1px solid var(--border)", borderRadius: 5 }}>
        <table className="ledger-table line-table">
          <thead>
            <tr>
              <th style={{ width: 32 }}>STT</th>
              <th>Tên hàng hóa</th>
              <th className="num" style={{ width: 52 }}>SL</th>
              <th className="num" style={{ width: 84 }}>Đơn giá</th>
              <th style={{ width: 64 }}>Thuế</th>
              <th className="num" style={{ width: 88 }}>Thành tiền</th>
              {!locked && <th style={{ width: 30 }} />}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={locked ? 6 : 7} style={{ textAlign: "center", padding: 18, color: "var(--muted)" }}>
                  Chưa có dòng hàng hóa.
                </td>
              </tr>
            ) : (
              items.map((ln, i) => {
                const selected = activeLineKey === `line.${ln.row_id}`;
                const vatVal = vatOptionValue(ln.vat_rate);
                return (
                  <tr key={ln.row_id} className={selected ? "row-selected" : undefined} onClick={() => onSelectLine(ln.row_id)}>
                    <td style={{ fontVariantNumeric: "tabular-nums" }}>{ln.row_id}</td>
                    <td>
                      <input className="line-input" disabled={locked} value={ln.description} placeholder="Tên hàng hóa..." onChange={(e) => patchRow(i, { description: e.target.value })} />
                      <div className="line-meta-inputs">
                        <input className="line-input line-input-sub" disabled={locked} value={ln.sku} placeholder="Mã hàng" onChange={(e) => patchRow(i, { sku: e.target.value })} />
                        <input className="line-input line-input-sub line-uom" disabled={locked} value={ln.uom} placeholder="ĐVT" onChange={(e) => patchRow(i, { uom: e.target.value })} />
                      </div>
                    </td>
                    <td className="num">
                      <input className="line-input line-xs num" disabled={locked} value={ln.quantity} onChange={(e) => patchRow(i, { quantity: e.target.value })} />
                    </td>
                    <td className="num">
                      <input className="line-input line-sm num" disabled={locked} value={ln.unit_price} onChange={(e) => patchRow(i, { unit_price: e.target.value })} />
                    </td>
                    <td>
                      <select className="line-select" disabled={locked} value={vatVal} onChange={(e) => patchRow(i, { vat_rate: e.target.value })}>
                        <option value="0">0%</option>
                        <option value="0.05">5%</option>
                        <option value="0.08">8%</option>
                        <option value="0.1">10%</option>
                        {!["0", "0.05", "0.08", "0.1"].includes(vatVal) && <option value={vatVal}>{ln.vat_rate}</option>}
                      </select>
                    </td>
                    <td className="num" style={{ fontWeight: 500, whiteSpace: "nowrap" }}>
                      <input className="line-input line-sm num" disabled={locked} value={ln.line_amount} onChange={(e) => patchRow(i, { line_amount: e.target.value })} />
                    </td>
                    {!locked && (
                      <td style={{ textAlign: "center" }}>
                        <button type="button" className="trash-btn" aria-label={`Xóa dòng ${ln.row_id}`} title="Xóa dòng" onClick={(e) => { e.stopPropagation(); removeRow(i); }}>
                          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                            <polyline points="3 6 5 6 21 6" /><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" /><path d="M10 11v6M14 11v6" />
                          </svg>
                        </button>
                      </td>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="line-foot">
        {!locked ? (
          <button type="button" className="btn-link" style={{ fontSize: 12.5 }} onClick={addRow}>
            + Thêm dòng
          </button>
        ) : <span />}
        {items.length > 0 && (
          <span className={isBalanced ? "arith-ok" : "arith-warn"}>
            {isBalanced ? "Khớp tổng dòng hàng và thuế" : `Chênh lệch: ${formatBigIntGrouped(diff)} ₫`}
          </span>
        )}
      </div>
    </div>
  );
}
