import type { EvidenceEntry } from "../../api";
import { formatAmountInput, stripAmountFormatting, valuesEqual } from "../../labels";

export interface HeaderFieldSpec {
  key: string;
  label: string;
  required?: boolean;
  full?: boolean;
}

export const MONEY_KEYS = new Set(["subtotal_amount", "total_tax_amount", "total_amount"]);

export const HEADER_FIELDS: HeaderFieldSpec[] = [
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

interface Props {
  draft: Record<string, string>;
  reason: string;
  locked: boolean;
  evJson: Record<string, EvidenceEntry>;
  origJson: Record<string, { raw?: string; normalized?: string | number | null }>;
  supplierOpts: string[];
  poOpts: string[];
  onDraftChange: (key: string, value: string) => void;
  onReasonChange: (value: string) => void;
  onFocusField: (key: string) => void;
  onBlurField: (key: string) => void;
}

export function ReviewHeaderForm({
  draft,
  reason,
  locked,
  evJson,
  origJson,
  supplierOpts,
  poOpts,
  onDraftChange,
  onReasonChange,
  onFocusField,
  onBlurField,
}: Props) {
  return (
    <div className="form-grid">
      {HEADER_FIELDS.map((f) => {
        const orig = origJson[f.key]?.normalized;
        const origStr = orig == null ? "" : String(orig);
        const curStr = draft[f.key] ?? "";
        const curCompare = MONEY_KEYS.has(f.key) ? stripAmountFormatting(curStr) : curStr;
        const changed = origStr !== "" && !valuesEqual(origStr, curCompare);
        const unverified = evJson[f.key]?.status === "unverified";
        return (
          <div className={`form-row${f.full ? " form-row-full" : ""}`} key={f.key}>
            <div className="form-label-head">
              <label htmlFor={`fld-${f.key}`}>
                {f.label}
                {f.required && <span className="req-star">*</span>}
              </label>
              {unverified && <span className="label-flag">Chưa đối chiếu</span>}
            </div>
            <input
              id={`fld-${f.key}`}
              list={f.key === "seller_name" ? "vp-supplier-list" : f.key === "po_reference" ? "vp-po-list" : undefined}
              className={unverified ? "input-warn" : undefined}
              disabled={locked}
              value={curStr}
              onFocus={() => onFocusField(f.key)}
              onBlur={() => onBlurField(f.key)}
              onChange={(e) => onDraftChange(f.key, e.target.value)}
            />
            {changed && (
              <div className="form-note-warn">
                Giá trị ban đầu: {MONEY_KEYS.has(f.key) ? formatAmountInput(origStr) : origStr}
              </div>
            )}
          </div>
        );
      })}
      <datalist id="vp-supplier-list">
        {supplierOpts.map((s) => (
          <option key={s} value={s} />
        ))}
      </datalist>
      <datalist id="vp-po-list">
        {poOpts.map((p) => (
          <option key={p} value={p} />
        ))}
      </datalist>
      <div className="form-row">
        <div className="form-label-head">
          <label htmlFor="fld-reason">Ghi chú chỉnh sửa</label>
        </div>
        <input
          id="fld-reason"
          disabled={locked}
          value={reason}
          placeholder="Nhập lý do khi lưu bản nháp..."
          onChange={(e) => onReasonChange(e.target.value)}
        />
      </div>
    </div>
  );
}
