"""Geometric table and line-item reconstruction baseline from Unified Document IR."""

from __future__ import annotations

from dataclasses import dataclass, field

from document_ai.ir import DocumentIR, TextToken
from domain.values import normalize_text_nfc

_NON_ITEM_MARKERS = ("cộng tiền hàng", "tiền thuế", "tổng thanh toán", "tổng cộng", "bằng chữ", "vat", "thuế suất")
_HEADER_MARKERS = ("stt", "mã hàng", "tên hàng", "đvt", "đơn giá", "thành tiền")


@dataclass(frozen=True)
class ReconstructedRow:
    row_id: str
    page: int
    tokens: list[TextToken] = field(default_factory=list)
    cells: dict[str, str] = field(default_factory=dict)


def _token_cy(tok: TextToken) -> float:
    ys = [p[1] for p in tok.polygon]
    return (min(ys) + max(ys)) / 2.0


def _token_height(tok: TextToken) -> float:
    ys = [p[1] for p in tok.polygon]
    return max(1.0, max(ys) - min(ys))


def _token_cx(tok: TextToken) -> float:
    xs = [p[0] for p in tok.polygon]
    return (min(xs) + max(xs)) / 2.0


def cluster_tokens_to_rows(tokens: list[TextToken], height_tol: float = 0.6) -> list[list[TextToken]]:
    """Group tokens into reading-order rows via normalized vertical baseline distance."""
    if not tokens:
        return []
    ordered = sorted(tokens, key=lambda t: (_token_cy(t), min(p[0] for p in t.polygon)))
    rows: list[list[TextToken]] = [[ordered[0]]]
    for tok in ordered[1:]:
        cur_row = rows[-1]
        ref_cy = sum(_token_cy(t) for t in cur_row) / len(cur_row)
        ref_h = sum(_token_height(t) for t in cur_row) / len(cur_row)
        if abs(_token_cy(tok) - ref_cy) <= max(4.0, ref_h * height_tol):
            cur_row.append(tok)
        else:
            rows.append([tok])
    for row in rows:
        row.sort(key=lambda t: min(p[0] for p in t.polygon))
    return rows


def _infer_column_role(cx: float, page_width: float) -> str:
    frac = cx / max(1.0, page_width)
    if frac < 0.09:
        return "row_id"
    if frac < 0.185:
        return "sku"
    if frac < 0.44:
        return "description"
    if frac < 0.50:
        return "uom"
    if frac < 0.56:
        return "quantity"
    if frac < 0.64:
        return "unit_price"
    if frac < 0.72:
        return "discount_amount"
    if frac < 0.82:
        return "line_amount"
    return "vat_rate"


def _row_text(row: list[TextToken]) -> str:
    return normalize_text_nfc(" ".join(t.text for t in row)).lower()


def _is_header_row(text: str) -> bool:
    hits = sum(1 for m in _HEADER_MARKERS if m in text)
    return hits >= 3


def _is_summary_row(text: str) -> bool:
    return any(text.startswith(m) for m in _NON_ITEM_MARKERS)


def reconstruct_table_rows(doc_ir: DocumentIR) -> list[ReconstructedRow]:
    """Reconstruct invoice line items across pages, skipping repeated headers and totals."""
    items: list[ReconstructedRow] = []
    seen_header = False
    for page in doc_ir.pages:
        rows = cluster_tokens_to_rows(page.tokens)
        for row in rows:
            txt = _row_text(row)
            if _is_header_row(txt):
                seen_header = True
                continue
            if not seen_header:
                continue
            if _is_summary_row(txt):
                break
            cells: dict[str, list[str]] = {}
            for tok in row:
                role = _infer_column_role(_token_cx(tok), float(page.width))
                cells.setdefault(role, []).append(tok.text)
            joined = {k: normalize_text_nfc(" ".join(v)) for k, v in cells.items()}
            first_token = joined.get("row_id", "")
            # Continuation description lines lack a numeric row index and merge into the previous item.
            if not first_token.isdigit() and items and "description" in joined and len(joined) <= 2:
                prev = items[-1]
                merged_cells = {**prev.cells, "description": normalize_text_nfc(prev.cells.get("description", "") + " " + joined["description"])}
                items[-1] = ReconstructedRow(prev.row_id, prev.page, [*prev.tokens, *row], merged_cells)
                continue
            if first_token.isdigit():
                items.append(ReconstructedRow(first_token, page.page, row, joined))
    return items
