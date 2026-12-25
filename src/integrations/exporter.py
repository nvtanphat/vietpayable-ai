"""Generic JSON and Excel invoice exports preserving exact Decimal strings and leading zeros."""

from __future__ import annotations

import json
from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook


def _json_default(obj: Any) -> str:
    if isinstance(obj, Decimal):
        return str(obj)
    return str(obj)


def export_invoice_json(payload: dict[str, Any]) -> bytes:
    """Export canonical invoice and matching state as formatted UTF-8 JSON."""
    return json.dumps(payload, indent=2, ensure_ascii=False, default=_json_default).encode("utf-8")


def export_invoices_excel(invoices: list[dict[str, Any]]) -> bytes:
    """Export approved/reviewed invoices to generic XLSX (no unverified MISA claim)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append([
        "document_id", "invoice_series", "invoice_number", "invoice_date",
        "seller_tax_id", "seller_name", "po_reference", "currency",
        "subtotal_amount", "total_tax_amount", "total_amount",
        "status", "erp_draft_id", "reason_codes",
    ])
    for inv in invoices:
        row = [
            str(inv.get("document_id", "")),
            str(inv.get("invoice_series", "")),
            str(inv.get("invoice_number", "")),
            str(inv.get("invoice_date", "")),
            str(inv.get("seller_tax_id", "")),
            str(inv.get("seller_name", "")),
            str(inv.get("po_reference", "")),
            str(inv.get("currency", "VND")),
            str(inv.get("subtotal_amount", "")),
            str(inv.get("total_tax_amount", "")),
            str(inv.get("total_amount", "")),
            str(inv.get("status", "")),
            str(inv.get("erp_draft_id", "")),
            ",".join(inv.get("reason_codes", [])),
        ]
        ws.append(row)
        # Force identifier and money columns as text to prevent Excel stripping leading zeros.
        for col_idx in (3, 5, 7, 9, 10, 11):
            ws.cell(row=ws.max_row, column=col_idx).number_format = "@"

    ws_lines = wb.create_sheet("LineItems")
    ws_lines.append(["document_id", "row_id", "sku", "description", "uom", "quantity", "unit_price", "line_amount", "vat_rate"])
    for inv in invoices:
        for ln in inv.get("line_items", []):
            ws_lines.append([
                str(inv.get("document_id", "")),
                str(ln.get("row_id", "")),
                str(ln.get("sku", "")),
                str(ln.get("description", "")),
                str(ln.get("uom", "")),
                str(ln.get("quantity", "")),
                str(ln.get("unit_price", "")),
                str(ln.get("line_amount", "")),
                str(ln.get("vat_rate", "")),
            ])
            for col_idx in (2, 3, 6, 7, 8, 9):
                ws_lines.cell(row=ws_lines.max_row, column=col_idx).number_format = "@"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
