import { LineItemEdit, formatVnd } from "../../api";
import { stripAmountFormatting } from "../../labels";

interface Props {
  items: LineItemEdit[];
  locked: boolean;
  editing: boolean;
  activeLineKey: string | null;
  subtotalRaw: string;
  taxRaw: string;
  totalRaw: string;
  onToggleEdit: () => void;
  onChange: (next: LineItemEdit[]) => void;
  onSelectLine: (rowId: string) => void;
  onRecalcTotals: (subtotal: string, tax: string, total: string) => void;
}

function toNum(raw: string): number {
  const n = Number(stripAmountFormatting(raw));
  return Number.isFinite(n) ? n : 0;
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
  editing,
  activeLineKey,
  subtotalRaw,
  taxRaw,
  totalRaw,
  onToggleEdit,
  onChange,
  onSelectLine,
  onRecalcTotals,
}: Props) {
  const sums = calcSums(items);
  const invSub = Math.round(toNum(subtotalRaw));
  const invTax = Math.round(toNum(taxRaw));
  const invTot = Math.round(toNum(totalRaw));
  const diffTotal = items.length > 0 ? invTot - sums.total : 0;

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
        {!locked && (
          <div className="btn-group">
            {items.length > 0 && (
              <button
                type="button"
                className="btn-link"
                style={{ fontSize: 12 }}
                onClick={() => onRecalcTotals(String(sums.subtotal), String(sums.tax), String(sums.total))}
              >
                Tính lại tổng
              </button>
            )}
            <button type="button" className="btn btn-sm" onClick={onToggleEdit}>
              {editing ? "Xong sửa dòng" : "Sửa dòng hàng"}
            </button>
          </div>
        )}
      </div>

      <div className="table-scroll" style={{ border: "1px solid #e2e8f0", borderRadius: 5 }}>
        <table className="ledger-table line-table">
          <thead>
            <tr>
              <th>STT</th>
              <th>Tên hàng hóa</th>
              <th>ĐVT</th>
              <th className="num">SL</th>
              <th className="num">Đơn giá</th>
              <th className="num">Thuế</th>
              <th className="num">Thành tiền</th>
              {editing && !locked && <th />}
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr><td colSpan={editing ? 8 : 7} style={{ textAlign: "center", padding: 18, color: "#64748b" }}>Chưa có dòng hàng hóa.</td></tr>
            ) : items.map((ln, i) => {
              const selected = activeLineKey === `line.${ln.row_id}`;
              return (
                <tr key={`${ln.row_id}-${i}`} className={selected ? "row-selected" : undefined} onClick={() => onSelectLine(ln.row_id)}>
                  <td style={{ fontVariantNumeric: "tabular-nums" }}>{ln.row_id}</td>
                  {editing && !locked ? (
                    <>
                      <td className="desc-cell">
                        <input className="line-input" value={ln.description} placeholder="Tên hàng" onChange={(e) => patchRow(i, { description: e.target.value })} />
                        <input className="line-input line-input-sub" value={ln.sku} placeholder="Mã hàng" onChange={(e) => patchRow(i, { sku: e.target.value })} />
                      </td>
                      <td><input className="line-input line-xs" value={ln.uom} onChange={(e) => patchRow(i, { uom: e.target.value })} /></td>
                      <td><input className="line-input line-xs num" value={ln.quantity} onChange={(e) => patchRow(i, { quantity: e.target.value })} /></td>
                      <td><input className="line-input line-sm num" value={ln.unit_price} onChange={(e) => patchRow(i, { unit_price: e.target.value })} /></td>
                      <td><input className="line-input line-xs num" value={ln.vat_rate} onChange={(e) => patchRow(i, { vat_rate: e.target.value })} /></td>
                      <td><input className="line-input line-sm num" value={ln.line_amount} onChange={(e) => patchRow(i, { line_amount: e.target.value })} /></td>
                      <td><button type="button" className="btn-link" style={{ color: "#b91c1c", fontSize: 12 }} onClick={(e) => { e.stopPropagation(); removeRow(i); }}>Xóa</button></td>
                    </>
                  ) : (
                    <>
                      <td className="desc-cell">
                        <div>{ln.description || "—"}</div>
                        {ln.sku ? <div className="sku-inline">{ln.sku}</div> : null}
                      </td>
                      <td>{ln.uom || "—"}</td>
                      <td className="num">{ln.quantity || "—"}</td>
                      <td className="num">{formatVnd(ln.unit_price)}</td>
                      <td className="num">{ln.vat_rate !== "" ? `${Math.round((toNum(ln.vat_rate) > 1 ? toNum(ln.vat_rate) : toNum(ln.vat_rate) * 100))}%` : "—"}</td>
                      <td className="num">{formatVnd(ln.line_amount)}</td>
                    </>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="line-foot">
        {editing && !locked ? (
          <button type="button" className="btn-link" style={{ fontSize: 12.5 }} onClick={addRow}>+ Thêm dòng hàng</button>
        ) : <span />}
        {items.length > 0 && (
          <span className={diffTotal === 0 && invSub === sums.subtotal && invTax === sums.tax ? "arith-ok" : "arith-warn"}>
            {diffTotal === 0 && invSub === sums.subtotal && invTax === sums.tax
              ? "Khớp tổng dòng hàng và thuế"
              : `Chênh lệch so với tổng dòng hàng: ${formatVnd(diffTotal)}`}
          </span>
        )}
      </div>
    </div>
  );
}
