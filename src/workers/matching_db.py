"""PostgreSQL-backed duplicate invoice detection and 3-way PO/GR matching."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconciliation.three_way_match import (
    GoodsReceiptLine,
    InvoiceMatchInput,
    InvoiceMatchLine,
    PurchaseOrderLine,
    match_invoice,
)


def _dec(val: Any) -> Decimal:
    return val if isinstance(val, Decimal) else Decimal(str(val or "0"))


def check_duplicate_invoice(conn: Any, inv_id: int, seller_tax_id: str | None, series: str | None, inv_num: str | None) -> bool:
    """Detect duplicate invoice by (seller_tax_id, invoice_series, invoice_number) in PostgreSQL."""
    if not seller_tax_id or not inv_num:
        return False
    row = conn.execute(
        "SELECT id FROM invoices WHERE id <> %s AND seller_tax_id = %s "
        "AND COALESCE(invoice_series, '') = COALESCE(%s, '') AND invoice_number = %s LIMIT 1",
        (inv_id, seller_tax_id, series, inv_num),
    ).fetchone()
    return row is not None


def run_db_three_way_match(
    conn: Any,
    inv_row: dict[str, Any],
    extracted: dict[str, Any],
    computed_total: Decimal,
    duplicate_detected: bool,
) -> tuple[str, list[str], dict[str, Any], bool]:
    """Run deterministic 3-way matching against purchase_orders & goods_receipts tables."""
    po_ref = (extracted.get("po_reference") or {}).get("normalized")
    po_nums = [str(po_ref)] if po_ref else []
    po_rows = (
        conn.execute("SELECT * FROM purchase_orders WHERE po_number = ANY(%s)", (po_nums,)).fetchall()
        if po_nums else []
    )
    gr_rows = (
        conn.execute("SELECT * FROM goods_receipts WHERE po_number = ANY(%s)", (po_nums,)).fetchall()
        if po_nums else []
    )
    po_lines = [
        PurchaseOrderLine(
            po_number=str(r["po_number"]), line_id=str(r["po_line_id"]),
            supplier_tax_id=str(r["supplier_tax_id"]), sku=str(r["sku"]), uom=str(r["uom"]),
            ordered_qty=_dec(r["ordered_qty"]), unit_price=_dec(r["unit_price"]),
            already_billed_qty=_dec(r["already_billed_qty"]),
        )
        for r in po_rows
    ]
    gr_lines = [
        GoodsReceiptLine(
            gr_number=str(r["gr_number"]), po_number=str(r["po_number"]), po_line_id=str(r["po_line_id"]),
            sku=str(r["sku"]), uom=str(r["uom"]), received_qty=_dec(r["received_qty"]),
        )
        for r in gr_rows
    ]
    inv_lines = [
        InvoiceMatchLine(
            line_id=str(ln.get("row_id") or idx),
            sku=(ln.get("sku") or {}).get("normalized"),
            description=str((ln.get("description") or {}).get("normalized") or ""),
            uom=str((ln.get("uom") or {}).get("normalized") or ""),
            quantity=_dec((ln.get("quantity") or {}).get("normalized")),
            unit_price=_dec((ln.get("unit_price") or {}).get("normalized")),
            line_amount=_dec((ln.get("line_amount") or {}).get("normalized")),
        )
        for idx, ln in enumerate(extracted.get("line_items") or [], start=1)
    ]
    printed_tot = _dec((extracted.get("total_amount") or {}).get("normalized"))
    seller_mst = str((extracted.get("seller_tax_id") or {}).get("normalized") or "")
    seen_keys = {str(inv_row["document_id"])} if duplicate_detected else set()
    res = match_invoice(
        InvoiceMatchInput(
            invoice_key=str(inv_row["document_id"]),
            content_sha256=str(inv_row["content_sha256"]),
            supplier_tax_id=seller_mst,
            po_numbers=po_nums,
            lines=inv_lines,
            printed_total=printed_tot,
            computed_total=computed_total,
        ),
        po_lines, gr_lines, seen_keys, set(),
    )
    if not po_nums:
        status = "missing_po"
    elif not po_rows:
        status = "po_not_found"
    elif res.auto_ready:
        status = "partial_receipt_ok" if "PARTIAL_RECEIPT_OK" in res.reason_codes else "matched"
    else:
        status = "exception"
    detail = {
        "status": status,
        "po_numbers": po_nums,
        "po_lines_found": len(po_rows),
        "gr_lines_found": len(gr_rows),
        "auto_ready": res.auto_ready,
        "reason_codes": res.reason_codes,
        "lines": [
            {
                "invoice_line_id": ln.invoice_line_id, "po_line_id": ln.po_line_id,
                "matched_sku": ln.matched_sku, "eligible_qty": str(ln.eligible_qty),
                "billed_qty": str(ln.billed_qty), "qty_variance": str(ln.qty_variance),
                "price_variance": str(ln.price_variance), "reason_codes": ln.reason_codes,
            }
            for ln in res.lines
        ],
    }
    return status, res.reason_codes, detail, bool(res.auto_ready and bool(po_rows))
