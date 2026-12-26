import { LineItemEdit, formatVnd } from "../../api";
import { stripAmountFormatting } from "../../labels";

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

function toNum(raw: string): number {
  const n = Number(stripAmountFormatting(raw));
  return Number.isFinite(n) ? n : 0;
}

function vatOptionValue(raw: string): string {
  const n = toNum(raw);
  const pct = n > 1 ? Math.round(n) : Math.round(n * 100);
  if ([0, 5, 8, 10].includes(pct)) return String(pct / 100);
  return raw || "0";
}

function calcSums(items: LineItemEdit[]): { subtotal: number; tax: number; total: number } {
  let subtotal = 0;
  let tax = 0;
  for (const it of items) {
    const lineAmt = Math.round(toNum(it.line_amount));
    const rate = toNum(it.vat_rate);
    const vatFrac = rate > 1 ? rate / 100 : rate;
    subtotal += lineAmt;
    tax += Math.round(lineAmt * vatFrac);
  }
  return { subtotal, tax, total: subtotal + tax };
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
  const sums = calcSums(items);
  const invSub = Math.round(toNum(subtotalRaw));
  const invTax = Math.round(toNum(taxRaw));
  const invTot = Math.round(toNum(totalRaw));
  const isBalanced = invTot - sums.total === 0 && invSub === sums.subtotal && invTax === sums.tax;

  function patchRow(idx: number, patch: Partial<LineItemEdit>) {
    const next = items.map((row, i) => {
      if (i !== idx) return row;
      const merged = { ...row, ...patch };
      if ("quantity" in patch || "unit_price" in patch) {
        const calcAmt = Math.round(toNum(merged.quantity) * toNum(merged.unit_price));
        if (calcAmt >= 0 && !("line_amount" in patch)) merged.line_amount = String(calcAmt);
      }
      return merged;
    });
    onChange(next);
  }

  function addRow() {
    const nextId = String(items.length + 1);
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
            onClick={() => onRecalcTotals(String(sums.subtotal), String(sums.tax), String(sums.total))}
          >
            Tính lại tổng
          </button>
        )}
      </div>

      <div className="table-scroll" style={{ border: "1px solid #e2e8f0", borderRadius: 5 }}>
        <table className="ledger-table line-table">
          <thead>
            <tr>
              <th style={{ width: 32 }}>STT</th>
              <th>Tên hàng hóa</th>
              <th className="num" style={{ width: 52 }}>SL</th>
              <th className="num" style={{ width: 84 }}>Đơn giá</th>
              <th style={{ width: 64 }}>Thuế</th>
              <th className="num" style={{ width: 88 }}>Thành tiền</th>
              {!locked && <th style={{ width: 32 }} />}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr><td colSpan={locked ? 6 : 7} style={{ textAlign: "center", padding: 18, color: "#64748b" }}>Chưa có dòng hàng hóa.</td></tr>
            ) : items.map((ln, i) => {
              const selected = activeLineKey === `line.${ln.row_id}`;
              const vatVal = vatOptionValue(ln.vat_rate);
              return (
                <tr key={`${ln.row_id}-${i}`} className={selected ? "row-selected" : undefined} onClick={() => onSelectLine(ln.row_id)}>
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
            })}
          </tbody>
        </table>
      </div>

      <div className="line-foot">
        {!locked ? (
          <button type="button" className="btn-link" style={{ fontSize: 12.5 }} onClick={addRow}>+ Thêm dòng</button>
        ) : <span />}
        {items.length > 0 && (
          <span className={isBalanced ? "arith-ok" : "arith-warn"}>
            {isBalanced ? "Khớp tổng dòng hàng và thuế" : `Chênh lệch: ${formatVnd(invTot - sums.total)}`}
          </span>
        )}
      </div>
    </div>
  );
}
