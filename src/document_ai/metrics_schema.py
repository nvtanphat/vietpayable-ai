"""Full extraction schema definitions and type-specific field comparison helpers."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from domain.config import load_yaml
from domain.values import normalize_identifier, normalize_text_nfc, normalize_uom

CRITICAL_FIELDS = (
    "invoice_number",
    "invoice_date",
    "seller_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
EXTRACTED_HEADER_FIELDS = (
    "invoice_series",
    "invoice_number",
    "invoice_date",
    "po_reference",
    "seller_tax_id",
    "seller_name",
    "buyer_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
FULL_SCHEMA_HEADER_FIELDS = (
    "invoice_form",
    "invoice_series",
    "invoice_number",
    "invoice_date",
    "currency",
    "po_reference",
    "seller_name",
    "seller_tax_id",
    "buyer_name",
    "buyer_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
LINE_ITEM_EXTRACTED_COLS = ("sku", "description", "uom", "quantity", "unit_price", "line_amount", "vat_rate")
LINE_ITEM_FULL_COLS = (
    "sku",
    "description",
    "uom",
    "quantity",
    "unit_price",
    "discount_rate",
    "discount_amount",
    "line_amount",
    "vat_rate",
    "vat_amount",
)
_MONEY_FIELDS = {
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
    "unit_price",
    "discount_amount",
    "line_amount",
    "vat_amount",
}
_RATE_FIELDS = {"vat_rate", "discount_rate"}
_QTY_FIELDS = {"quantity"}
_ID_FIELDS = {
    "invoice_form",
    "invoice_series",
    "invoice_number",
    "po_reference",
    "seller_tax_id",
    "buyer_tax_id",
    "sku",
    "currency",
}


def _tolerances() -> tuple[Decimal, Decimal, Decimal]:
    tol = load_yaml("configs/evaluation_policy.yaml")["tolerances"]
    return Decimal(str(tol["quantity_abs"])), Decimal(str(tol["money_abs"])), Decimal(str(tol["rate_abs"]))


def parse_decimal_safe(value: Any) -> Decimal | None:
    if value is None:
        return None
    raw = normalize_text_nfc(str(value)).strip()
    if not raw:
        return None
    is_pct = raw.endswith("%")
    cleaned = raw.rstrip("%").strip().replace(",", "")
    try:
        dec = Decimal(cleaned)
        return dec / Decimal("100") if is_pct else dec
    except InvalidOperation:
        return None


def norm_num(value: Any) -> str:
    dec = parse_decimal_safe(value)
    if dec is None:
        return normalize_text_nfc(str(value)) if value is not None else ""
    return format(dec.normalize(), "f") if dec != 0 else "0"


def norm_field(value: Any, field_name: str) -> str:
    if value is None:
        return ""
    s = normalize_text_nfc(str(value)).strip()
    if not s:
        return ""
    if field_name in _MONEY_FIELDS or field_name in _QTY_FIELDS or field_name in _RATE_FIELDS:
        return norm_num(s)
    if field_name in _ID_FIELDS:
        return normalize_identifier(s)
    if field_name == "uom":
        return normalize_uom(s)
    return " ".join(s.split())


def fields_equal(pred: Any, gold: Any, field_name: str) -> bool:
    """Compare predicted vs gold value with type-appropriate tolerances (no mixing qty/money)."""
    g_raw = "" if gold is None else normalize_text_nfc(str(gold)).strip()
    p_raw = "" if pred is None else normalize_text_nfc(str(pred)).strip()
    if not g_raw or not p_raw:
        return g_raw == p_raw
    qty_tol, money_tol, rate_tol = _tolerances()
    if field_name in _QTY_FIELDS:
        pg, pp = parse_decimal_safe(g_raw), parse_decimal_safe(p_raw)
        return pg is not None and pp is not None and abs(pp - pg) <= qty_tol
    if field_name in _MONEY_FIELDS:
        pg, pp = parse_decimal_safe(g_raw), parse_decimal_safe(p_raw)
        return pg is not None and pp is not None and abs(pp - pg) <= money_tol
    if field_name in _RATE_FIELDS:
        pg, pp = parse_decimal_safe(g_raw), parse_decimal_safe(p_raw)
        if pg is not None and pg > Decimal("1"):
            pg = pg / Decimal("100")
        if pp is not None and pp > Decimal("1"):
            pp = pp / Decimal("100")
        return pg is not None and pp is not None and abs(pp - pg) <= rate_tol
    if field_name == "sku":
        return normalize_identifier(p_raw).upper() == normalize_identifier(g_raw).upper()
    return norm_field(p_raw, field_name) == norm_field(g_raw, field_name)


def row_signature(row: dict[str, Any], cols: tuple[str, ...]) -> tuple[str, ...]:
    vals: list[str] = []
    for c in cols:
        if c in _RATE_FIELDS:
            d = parse_decimal_safe(row.get(c))
            if d is not None and d > Decimal("1"):
                d = d / Decimal("100")
            vals.append(format(d.normalize(), "f") if d is not None and d != 0 else ("0" if d == 0 else ""))
        elif c == "sku":
            vals.append(norm_field(row.get(c), c).upper())
        else:
            vals.append(norm_field(row.get(c), c))
    return tuple(vals)
