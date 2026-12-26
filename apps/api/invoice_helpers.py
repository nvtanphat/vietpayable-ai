"""Shared invoice edit, sorting, and export record helpers for API routes."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException

_SORT_MAP = {
    "newest": "id DESC",
    "amount_desc": "COALESCE(total_amount, 0) DESC, id DESC",
    "amount_asc": "COALESCE(total_amount, 0) ASC, id DESC",
    "date_desc": "COALESCE(invoice_date, '') DESC, id DESC",
    "invoice_number": "COALESCE(invoice_number, '') ASC, id DESC",
}


def resolve_sort_sql(sort: str | None) -> str:
    """Return a whitelisted SQL ORDER BY clause (safe against SQL injection)."""
    if not sort:
        return _SORT_MAP["newest"]
    clause = _SORT_MAP.get(sort.strip())
    if clause is None:
        raise HTTPException(status_code=400, detail=f"Unsupported sort option: {sort}")
    return clause


def _norm_dec(raw: str, label: str) -> str:
    text = raw.strip()
    if not text:
        return "0"
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise HTTPException(status_code=400, detail=f"Invalid number for {label}: {raw}") from exc
    if dec < 0:
        raise HTTPException(status_code=400, detail=f"{label} must be non-negative")
    return format(dec.normalize(), "f") if dec != 0 else "0"


def _build_cell(prev: dict[str, Any], rid: str, key: str, val: str, numeric: bool = False) -> dict[str, Any]:
    clean = _norm_dec(val, f"line[{rid}].{key}") if numeric else val.strip()
    raw_prev = prev.get(key)
    prev_cell: dict[str, Any] = dict(raw_prev) if isinstance(raw_prev, dict) else {}
    prev_val = str(prev_cell.get("normalized") or "")
    source = str(prev_cell.get("source") or "extracted") if prev_val == clean else "user_corrected"
    return {
        **prev_cell,
        "raw": str(prev_cell.get("raw") or clean),
        "normalized": clean,
        "source": source,
    }


def merge_line_item_edits(
    existing_lines: list[dict[str, Any]],
    edits: list[Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate and apply user-edited line items while preserving existing evidence spans."""
    by_id = {str(ln.get("row_id") or i): ln for i, ln in enumerate(existing_lines, start=1)}
    seen_ids: set[str] = set()
    updated: list[dict[str, Any]] = []
    for idx, ed in enumerate(edits, start=1):
        rid = str(ed.row_id or idx).strip() or str(idx)
        if rid in seen_ids:
            raise HTTPException(status_code=400, detail=f"Duplicate line item row_id: {rid}")
        seen_ids.add(rid)
        prev = by_id.get(rid, {})
        row: dict[str, Any] = {
            "row_id": rid,
            "sku": _build_cell(prev, rid, "sku", ed.sku),
            "description": _build_cell(prev, rid, "description", ed.description),
            "uom": _build_cell(prev, rid, "uom", ed.uom),
            "quantity": _build_cell(prev, rid, "quantity", ed.quantity, numeric=True),
            "unit_price": _build_cell(prev, rid, "unit_price", ed.unit_price, numeric=True),
            "line_amount": _build_cell(prev, rid, "line_amount", ed.line_amount, numeric=True),
            "vat_rate": _build_cell(prev, rid, "vat_rate", ed.vat_rate, numeric=True),
        }
        for link_key in ("purchase_order", "po_detail", "purchase_receipt", "pr_detail"):
            if prev.get(link_key):
                row[link_key] = prev[link_key]
        updated.append(row)
    return updated, existing_lines


def check_approval_blockers(inv: dict[str, Any]) -> list[str]:
    """Return blocking reason codes or missing critical fields prohibiting approval."""
    from domain.config import load_yaml

    blocking_cfg = set(load_yaml("configs/matching_policy.yaml").get("blocking_approval_codes", []))
    found = [str(c) for c in (inv.get("reason_codes_json") or []) if str(c) in blocking_cfg]
    for f in ("invoice_number", "invoice_date", "seller_tax_id", "total_amount"):
        val = inv.get(f)
        if val is None or str(val).strip() == "":
            found.append(f"MISSING_{f.upper()}")
    sub, tax, tot = inv.get("subtotal_amount"), inv.get("total_tax_amount"), inv.get("total_amount")
    if (
        sub is not None
        and tax is not None
        and tot is not None
        and abs((Decimal(str(sub)) + Decimal(str(tax))) - Decimal(str(tot))) > Decimal("1")
        and "ARITHMETIC_MISMATCH" not in found
    ):
        found.append("ARITHMETIC_MISMATCH")
    return sorted(set(found))


def invoice_row_to_export_record(inv: dict[str, Any]) -> dict[str, Any]:
    """Serialize a PostgreSQL invoices row for JSON or Excel export."""
    return {
        "document_id": inv["document_id"],
        "invoice_series": inv["invoice_series"],
        "invoice_number": inv["invoice_number"],
        "invoice_date": inv["invoice_date"],
        "seller_tax_id": inv["seller_tax_id"],
        "seller_name": inv["seller_name"],
        "po_reference": inv["po_reference"],
        "currency": inv["currency"],
        "subtotal_amount": str(inv["subtotal_amount"]) if inv["subtotal_amount"] is not None else "",
        "total_tax_amount": str(inv["total_tax_amount"]) if inv["total_tax_amount"] is not None else "",
        "total_amount": str(inv["total_amount"]) if inv["total_amount"] is not None else "",
        "status": inv["status"],
        "match_status": inv.get("match_status", ""),
        "erp_draft_id": inv["erp_draft_id"] or "",
        "reason_codes": list(inv["reason_codes_json"] or []),
        "line_items": [
            {
                "row_id": ln.get("row_id", ""),
                "sku": (ln.get("sku") or {}).get("normalized", ""),
                "description": (ln.get("description") or {}).get("normalized", ""),
                "uom": (ln.get("uom") or {}).get("normalized", ""),
                "quantity": str((ln.get("quantity") or {}).get("normalized", "")),
                "unit_price": str((ln.get("unit_price") or {}).get("normalized", "")),
                "line_amount": str((ln.get("line_amount") or {}).get("normalized", "")),
                "vat_rate": str((ln.get("vat_rate") or {}).get("normalized", "")),
            }
            for ln in (inv["extracted_json"] or {}).get("line_items", [])
        ],
    }
