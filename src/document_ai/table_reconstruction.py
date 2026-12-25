"""Geometric table and line-item reconstruction baseline from Unified Document IR."""

from __future__ import annotations

from dataclasses import dataclass, field

from document_ai.ir import DocumentIR, TextToken
from domain.values import normalize_text_nfc

_NON_ITEM_MARKERS = ("cộng tiền hàng", "tổng tiền thuế", "tiền thuế gtgt", "tổng thanh toán", "tổng cộng tiền", "số tiền viết bằng chữ", "loại thuế suất", "thuế suất ")
_HEADER_MARKERS = ("stt", "mã hàng", "tên hàng", "đvt", "đơn giá", "thành tiền")
_HEADER_ROLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("row_id", ("stt",)),
    ("sku", ("mã hàng",)),
    ("description", ("tên hàng hóa, dịch vụ", "tên hàng hóa", "tên hàng")),
    ("uom", ("đvt",)),
    ("quantity", ("sl", "số lượng")),
    ("unit_price", ("đơn giá",)),
    ("discount_rate", ("% ck",)),
    ("discount_amount", ("tiền ck", "ck")),
    ("line_amount", ("thành tiền",)),
    ("vat_rate", ("ts gtgt", "vat", "thuế suất")),
)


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


def _build_header_bounds(row: list[TextToken], page_width: float) -> list[tuple[str, float, float]]:
    """Anchor column horizontal boundaries dynamically from exact header phrase spans."""
    anchors: list[tuple[float, float, str]] = []
    i = 0
    while i < len(row):
        matched: tuple[str, int] | None = None
        for span in (5, 4, 3, 2, 1):
            if i + span > len(row):
                continue
            phrase = normalize_text_nfc(" ".join(t.text for t in row[i : i + span])).lower()
            for role, keys in _HEADER_ROLES:
                if phrase in keys:
                    matched = (role, span)
                    break
            if matched:
                break
        if matched:
            role, span = matched
            if not any(r == role for _, _, r in anchors):
                x0 = min(p[0] for p in row[i].polygon)
                x1 = max(p[0] for p in row[i + span - 1].polygon)
                anchors.append((x0, x1, role))
            i += span
        else:
            i += 1
    if len(anchors) < 4:
        return []
    anchors.sort()
    bounds: list[tuple[str, float, float]] = []
    for idx, (x0, x1, role) in enumerate(anchors):
        if idx == 0:
            left = 0.0
        elif role == "description":
            left = anchors[idx - 1][1] + 4.0
        elif anchors[idx - 1][2] == "description":
            left = x0 - 4.0
        else:
            left = (anchors[idx - 1][1] + x0) / 2.0
        if idx + 1 == len(anchors):
            right = page_width
        elif anchors[idx + 1][2] == "description":
            right = x1 + 4.0
        elif role == "description":
            right = anchors[idx + 1][0] - 4.0
        else:
            right = (x1 + anchors[idx + 1][0]) / 2.0
        bounds.append((role, left, right))
    return bounds


def _role_for_token(tok: TextToken, page_width: float, bounds: list[tuple[str, float, float]]) -> str:
    if not bounds:
        return _infer_column_role(_token_cx(tok), page_width)
    cx = _token_cx(tok)
    for role, left, right in bounds:
        if left <= cx < right:
            return role
    return bounds[-1][0]


def _is_header_row(text: str) -> bool:
    return sum(1 for m in _HEADER_MARKERS if m in text) >= 3


def _is_summary_row(text: str) -> bool:
    return any(m in text for m in _NON_ITEM_MARKERS)


def reconstruct_table_rows(doc_ir: DocumentIR) -> list[ReconstructedRow]:
    """Reconstruct invoice line items across pages, skipping repeated headers and totals."""
    items: list[ReconstructedRow] = []
    seen_header = False
    bounds: list[tuple[str, float, float]] = []
    for page in doc_ir.pages:
        rows = cluster_tokens_to_rows(page.tokens)
        for row in rows:
            txt = _row_text(row)
            if _is_header_row(txt):
                seen_header = True
                new_bounds = _build_header_bounds(row, float(page.width))
                if new_bounds:
                    bounds = new_bounds
                continue
            if not seen_header:
                continue
            if _is_summary_row(txt):
                break
            cells: dict[str, list[str]] = {}
            for tok in row:
                role = _role_for_token(tok, float(page.width), bounds)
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
