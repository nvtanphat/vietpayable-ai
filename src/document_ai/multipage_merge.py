"""Deterministic cross-page invoice extraction merge (prevents multi-page JSON truncation)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from domain.values import normalize_identifier, normalize_text_nfc, parse_decimal_locale

_HEADER_FIELDS = (
    "invoice_series",
    "invoice_number",
    "invoice_date",
    "po_reference",
    "seller_tax_id",
    "seller_name",
    "buyer_tax_id",
)
_TOTAL_FIELDS = ("subtotal_amount", "total_tax_amount", "total_amount")


def parse_money_tolerant(value: Any) -> Decimal | None:
    """Parse canonical or Vietnamese thousand-dot money string into Decimal safely."""
    if value is None:
        return None
    raw = normalize_text_nfc(str(value)).strip()
    if not raw:
        return None
    has_vi_dots = raw.count(".") >= 1 and all(len(p) == 3 for p in raw.split(".")[1:])
    has_en_commas = "," in raw and "." not in raw and all(len(p) == 3 for p in raw.split(",")[1:])
    if has_en_commas and raw.count(",") == 1:
        order: tuple[str, ...] = ("en", "vi")
    elif ("," in raw and not has_en_commas) or has_vi_dots:
        order = ("vi", "en")
    else:
        order = ("en", "vi")
    for loc in order:
        try:
            return parse_decimal_locale(raw, locale=loc)
        except ValueError:
            continue
    return None


def _pick_header_value(page_preds: list[dict[str, Any]], field: str) -> tuple[Any, bool]:
    values: list[str] = []
    chosen: Any = None
    for pred in page_preds:
        val = pred.get(field)
        if val is None or str(val).strip() == "":
            continue
        norm = normalize_identifier(str(val))
        if chosen is None:
            chosen = val
        if norm not in values:
            values.append(norm)
    return chosen, len(values) > 1


def _row_dedup_key(row: dict[str, Any]) -> tuple[str, str, str]:
    rid = normalize_identifier(str(row.get("row_id") or ""))
    sku = normalize_identifier(str(row.get("sku") or "")).upper()
    amt = parse_money_tolerant(row.get("line_amount"))
    amt_str = format(amt.normalize(), "f") if amt is not None and amt != 0 else ("0" if amt == 0 else "")
    return (rid, sku, amt_str)


def merge_page_extractions(page_preds: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-page JSON extractions into one canonical invoice with conflict flags."""
    if not page_preds:
        return {"line_items": [], "merge_flags": ["NO_PAGES"]}

    merged: dict[str, Any] = {}
    flags: list[str] = []
    for field in _HEADER_FIELDS:
        val, conflict = _pick_header_value(page_preds, field)
        merged[field] = val
        if conflict:
            flags.append(f"CROSS_PAGE_CONFLICT:{field}")

    # Totals belong to the final page that reports them (never page-1 subtotals).
    for field in _TOTAL_FIELDS:
        chosen = None
        for pred in reversed(page_preds):
            val = pred.get(field)
            if val is not None and str(val).strip() != "":
                chosen = val
                break
        merged[field] = chosen

    items: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    dup_count = 0
    for pred in page_preds:
        for row in pred.get("line_items") or []:
            if not isinstance(row, dict):
                continue
            key = _row_dedup_key(row)
            if key[0] and key in seen_keys:
                dup_count += 1
                continue
            if key[0]:
                seen_keys.add(key)
            items.append(row)
    if dup_count:
        flags.append(f"DEDUPLICATED_BOUNDARY_ROWS:{dup_count}")

    # Detect non-contiguous numeric row IDs so dropped boundary rows always route to review.
    num_ids = sorted({int(str(r.get("row_id") or "").strip()) for r in items if str(r.get("row_id") or "").strip().isdigit()})
    if num_ids:
        missing_ids = [i for i in range(1, num_ids[-1] + 1) if i not in set(num_ids)]
        if missing_ids:
            flags.append(f"ROW_ID_GAP:{','.join(str(x) for x in missing_ids[:10])}")

    # Flag arithmetic mismatch against merged line sums without auto-correcting printed totals.
    line_sum = Decimal("0")
    all_lines_parsed = bool(items)
    for row in items:
        amt = parse_money_tolerant(row.get("line_amount"))
        if amt is None:
            all_lines_parsed = False
        else:
            line_sum += amt
    sub = parse_money_tolerant(merged.get("subtotal_amount"))
    if all_lines_parsed and sub is not None and abs(line_sum - sub) > Decimal("1"):
        flags.append("CROSS_PAGE_SUBTOTAL_MISMATCH")

    merged["line_items"] = items
    merged["merge_flags"] = flags
    return merged
