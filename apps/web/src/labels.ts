export const STATUS_VI: Record<string, string> = {
  queued: "Đang xử lý",
  needs_review: "Cần rà soát",
  ready_for_approval: "Sẵn sàng duyệt",
  approved: "Đã duyệt",
  rejected: "Đã từ chối",
  draft_created: "Đã tạo nháp ERP",
  failed: "Lỗi xử lý",
};

export const MATCH_VI: Record<string, string> = {
  matched: "Khớp PO",
  partial_receipt_ok: "Nhận một phần",
  exception: "Lệch đối soát PO",
  missing_po: "Thiếu số PO",
  po_not_found: "Không thấy PO",
  pending_po: "Chờ đối soát",
};

export const ROUTE_VI: Record<string, string> = {
  xml: "XML",
  digital_pdf: "PDF điện tử",
  scan: "Bản scan",
  photo: "Ảnh chụp",
};

const REASON_VI: Record<string, string> = {
  MATCHED: "Khớp đơn mua hàng",
  PARTIAL_RECEIPT_OK: "Giao hàng một phần hợp lệ",
  HUMAN_REVIEW_VLM_ROUTE: "Hóa đơn ảnh/scan cần kế toán rà soát",
  XML_SIGNATURE_UNVERIFIED: "Chưa xác thực chữ ký số XML",
  PO_MATCH_REQUIRED: "Chưa có dữ liệu đơn mua hàng để đối soát",
  UNKNOWN_SKU: "Mã hàng chưa có trong đơn mua hàng",
  AMOUNT_MISMATCH: "Số tiền không khớp",
  ARITHMETIC_MISMATCH: "Phép tính dòng hàng hoặc tổng tiền không khớp",
  QTY_MISMATCH: "Chênh lệch số lượng so với phiếu nhập/PO",
  PRICE_MISMATCH: "Chênh lệch đơn giá so với PO",
  TAX_MISMATCH: "Chênh lệch thuế GTGT",
  DUPLICATE_INVOICE: "Nghi ngờ trùng hóa đơn",
  SUPPLIER_MISMATCH: "Nhà cung cấp không khớp với PO",
  MISSING_PO: "Thiếu số tham chiếu PO trên hóa đơn",
  OVER_ALLOCATION: "Vượt số lượng đủ điều kiện lập hóa đơn",
  UNSUPPORTED_CRITICAL_FIELD: "Có trường bắt buộc chưa kiểm chứng được trên chứng từ",
  SCHEMA_INVALID: "Dữ liệu trích xuất thiếu cấu trúc hợp lệ",
};

export function translateReason(code: string): string {
  return REASON_VI[code] ?? code.replace(/_/g, " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
}

export function visibleWarningCodes(codes: string[] | null | undefined): string[] {
  return (codes ?? []).filter((c) => c !== "MATCHED" && c !== "PARTIAL_RECEIPT_OK");
}

export function formatAmountInput(raw: string | number | null | undefined): string {
  if (raw === null || raw === undefined || String(raw).trim() === "") return "";
  const text = String(raw).trim();
  const neg = text.startsWith("-");
  const clean = neg ? text.slice(1) : text;
  const [intPart] = clean.split(".");
  if (!/^\d+$/.test(intPart)) return text;
  return `${neg ? "-" : ""}${intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ".")}`;
}

export function stripAmountFormatting(formatted: string): string {
  return formatted.replace(/[.\s₫]/g, "").replace(",", ".");
}

/** Compare extracted original vs editable value numerically so "100" equals "100.00". */
export function valuesEqual(a: string, b: string): boolean {
  const sa = a.trim();
  const sb = b.trim();
  if (sa === sb) return true;
  if (!sa || !sb) return false;
  const numPattern = /^-?\d+(\.\d+)?$/;
  if (numPattern.test(sa) && numPattern.test(sb)) {
    return Number(sa) === Number(sb);
  }
  return false;
}

/** Format minified single-line XML for readable inspection without extra dependencies. */
export function prettyFormatXml(raw: string): string {
  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(raw, "application/xml");
    if (doc.querySelector("parsererror")) return raw;
    const serializeNode = (node: Node, depth: number): string => {
      const pad = "  ".repeat(depth);
      if (node.nodeType === Node.TEXT_NODE) {
        const text = (node.nodeValue ?? "").trim();
        return text ? `${pad}${text}\n` : "";
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return "";
      const el = node as Element;
      const attrs = Array.from(el.attributes).map((at) => ` ${at.name}="${at.value}"`).join("");
      const children = Array.from(el.childNodes).filter((c) => c.nodeType !== Node.TEXT_NODE || (c.nodeValue ?? "").trim() !== "");
      if (children.length === 0) return `${pad}<${el.tagName}${attrs} />\n`;
      if (children.length === 1 && children[0].nodeType === Node.TEXT_NODE) {
        return `${pad}<${el.tagName}${attrs}>${(children[0].nodeValue ?? "").trim()}</${el.tagName}>\n`;
      }
      const inner = children.map((c) => serializeNode(c, depth + 1)).join("");
      return `${pad}<${el.tagName}${attrs}>\n${inner}${pad}</${el.tagName}>\n`;
    };
    const header = raw.trim().startsWith("<?xml") ? `${raw.trim().slice(0, raw.trim().indexOf("?>") + 2)}\n` : "";
    return `${header}${serializeNode(doc.documentElement, 0)}`.trimEnd();
  } catch {
    return raw;
  }
}
