/** Exact string-backed BigInt decimal arithmetic (zero floating-point drift for VND & quantities). */

export interface ExactDecimal {
  scaled: bigint;
  scale: number;
}

const DEC_RE = /^(-)?(\d+)(?:\.(\d+))?$/;
const ZERO: ExactDecimal = { scaled: 0n, scale: 0 };

function pow10(n: number): bigint {
  let out = 1n;
  for (let i = 0; i < n; i += 1) out *= 10n;
  return out;
}

export function stripAmountFormatting(formatted: string): string {
  return formatted.replace(/[.\s₫]/g, "").replace(",", ".");
}

export function parseExactDecimal(raw: string | number | null | undefined, stripVi = false): ExactDecimal | null {
  if (raw === null || raw === undefined) return null;
  let text = String(raw).trim();
  if (!text) return null;
  if (stripVi) {
    text = text.replace(/[\s₫]/g, "");
    if (text.includes(",") && text.includes(".")) {
      text = text.replace(/\./g, "").replace(",", ".");
    } else if (text.includes(",")) {
      text = text.replace(",", ".");
    } else if (/^-?\d{1,3}(?:\.\d{3})+$/.test(text)) {
      text = text.replace(/\./g, "");
    }
  }
  const m = text.match(DEC_RE);
  if (!m) return null;
  const neg = m[1] === "-";
  const intPart = m[2];
  const fracPart = m[3] ?? "";
  const scaled = BigInt(intPart + fracPart) * (neg ? -1n : 1n);
  return { scaled, scale: fracPart.length };
}

export function decOrZero(raw: string | number | null | undefined, stripVi = false): ExactDecimal {
  return parseExactDecimal(raw, stripVi) ?? ZERO;
}

export function decAdd(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  const scale = Math.max(a.scale, b.scale);
  return {
    scaled: a.scaled * pow10(scale - a.scale) + b.scaled * pow10(scale - b.scale),
    scale,
  };
}

export function decSub(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  return decAdd(a, { scaled: -b.scaled, scale: b.scale });
}

export function decMul(a: ExactDecimal, b: ExactDecimal): ExactDecimal {
  return { scaled: a.scaled * b.scaled, scale: a.scale + b.scale };
}

/** Round to integer VND using ROUND_HALF_UP (matches Python Decimal.quantize). */
export function decRoundHalfUpInt(a: ExactDecimal): bigint {
  if (a.scale === 0) return a.scaled;
  const div = pow10(a.scale);
  const neg = a.scaled < 0n;
  const abs = neg ? -a.scaled : a.scaled;
  const q = abs / div;
  const r = abs % div;
  const rounded = r * 2n >= div ? q + 1n : q;
  return neg ? -rounded : rounded;
}

export function decEqual(a: ExactDecimal, b: ExactDecimal): boolean {
  const scale = Math.max(a.scale, b.scale);
  return a.scaled * pow10(scale - a.scale) === b.scaled * pow10(scale - b.scale);
}

export function decCompare(a: ExactDecimal, b: ExactDecimal): number {
  const scale = Math.max(a.scale, b.scale);
  const av = a.scaled * pow10(scale - a.scale);
  const bv = b.scaled * pow10(scale - b.scale);
  return av === bv ? 0 : av < bv ? -1 : 1;
}

export function decIsZero(a: ExactDecimal): boolean {
  return a.scaled === 0n;
}

export function decNormalizeRate(raw: string): ExactDecimal {
  const d = decOrZero(raw.replace("%", "").trim());
  const one = { scaled: 1n, scale: 0 };
  if (raw.includes("%") || decCompare(d, one) > 0) {
    return { scaled: d.scaled, scale: d.scale + 2 };
  }
  return d;
}

export function formatBigIntGrouped(val: bigint): string {
  const neg = val < 0n;
  const s = (neg ? -val : val).toString();
  return `${neg ? "-" : ""}${s.replace(/\B(?=(\d{3})+(?!\d))/g, ".")}`;
}

export function formatAmountExact(raw: string | number | null | undefined): string {
  const d = parseExactDecimal(raw);
  if (!d) return raw === null || raw === undefined ? "" : String(raw).trim();
  return formatBigIntGrouped(decRoundHalfUpInt(d));
}

export function formatVndExact(raw: string | number | null | undefined): string {
  const d = parseExactDecimal(raw);
  if (!d) return "—";
  return `${formatBigIntGrouped(decRoundHalfUpInt(d))} ₫`;
}

export function nextNumericRowId(items: Array<{ row_id: string }>): string {
  let maxId = 0;
  for (const it of items) {
    if (/^\d+$/.test(it.row_id.trim())) {
      const n = Number(it.row_id.trim());
      if (n > maxId) maxId = n;
    }
  }
  return String(maxId + 1);
}

export interface InvoiceSums {
  subtotal: bigint;
  tax: bigint;
  total: bigint;
}

export function calcInvoiceSumsExact(
  items: Array<{ line_amount: string; vat_rate: string }>
): InvoiceSums {
  let subtotal = 0n;
  let tax = 0n;
  for (const it of items) {
    const lineAmt = decRoundHalfUpInt(decOrZero(it.line_amount, true));
    const rate = decNormalizeRate(it.vat_rate);
    const lineTax = decRoundHalfUpInt(decMul({ scaled: lineAmt, scale: 0 }, rate));
    subtotal += lineAmt;
    tax += lineTax;
  }
  return { subtotal, tax, total: subtotal + tax };
}
