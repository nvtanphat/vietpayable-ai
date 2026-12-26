"""Unit tests for API invoice helper functions (sort whitelist, line-item edits, export)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from apps.api.invoice_helpers import invoice_row_to_export_record, merge_line_item_edits, resolve_sort_sql
from apps.api.schemas import LineItemEditIn


def test_resolve_sort_sql_whitelists_options() -> None:
    assert resolve_sort_sql(None) == "id DESC"
    assert resolve_sort_sql("amount_desc") == "COALESCE(total_amount, 0) DESC, id DESC"
    with pytest.raises(HTTPException) as exc:
        resolve_sort_sql("id; DROP TABLE invoices;--")
    assert exc.value.status_code == 400


def test_merge_line_item_edits_validates_decimal_and_preserves_evidence() -> None:
    existing = [{
        "row_id": "1",
        "sku": {"raw": "BLT-1", "normalized": "BLT-1", "evidence": {"page": 1}},
        "description": {"raw": "Bolt", "normalized": "Bolt"},
        "uom": {"raw": "hop", "normalized": "hop"},
        "quantity": {"raw": "10", "normalized": "10"},
        "unit_price": {"raw": "1000", "normalized": "1000"},
        "line_amount": {"raw": "10000", "normalized": "10000"},
        "vat_rate": {"raw": "0.08", "normalized": "0.08"},
        "purchase_order": "PO-1",
    }]
    edits = [LineItemEditIn(row_id="1", sku="BLT-1", description="Bolt M12", uom="hop", quantity="12", unit_price="1000", line_amount="12000", vat_rate="0.08")]
    updated, _ = merge_line_item_edits(existing, edits)
    assert updated[0]["sku"]["evidence"] == {"page": 1}
    assert updated[0]["sku"]["source"] == "extracted"
    assert updated[0]["quantity"]["source"] == "user_corrected"
    assert updated[0]["quantity"]["normalized"] == "12"
    assert updated[0]["purchase_order"] == "PO-1"

    bad = [LineItemEditIn(row_id="1", quantity="-5")]
    with pytest.raises(HTTPException) as exc:
        merge_line_item_edits(existing, bad)
    assert exc.value.status_code == 400

    dup = [LineItemEditIn(row_id="2", description="A"), LineItemEditIn(row_id="2", description="B")]
    with pytest.raises(HTTPException) as exc2:
        merge_line_item_edits(existing, dup)
    assert exc2.value.status_code == 400
    assert "Duplicate line item row_id" in str(exc2.value.detail)


def test_approval_blockers_catch_business_errors_and_math_mismatch() -> None:
    from apps.api.invoice_helpers import check_approval_blockers

    bad_inv = {
        "invoice_number": "0001", "invoice_date": "2026-06-15", "seller_tax_id": "9999000001",
        "subtotal_amount": "10000", "total_tax_amount": "800", "total_amount": "11800",
        "reason_codes_json": ["DUPLICATE_INVOICE", "HUMAN_REVIEW_VLM_ROUTE"],
    }
    blockers = check_approval_blockers(bad_inv)
    assert "DUPLICATE_INVOICE" in blockers
    assert "ARITHMETIC_MISMATCH" in blockers
    assert "HUMAN_REVIEW_VLM_ROUTE" not in blockers

    ok_inv = {
        "invoice_number": "0001", "invoice_date": "2026-06-15", "seller_tax_id": "9999000001",
        "subtotal_amount": "10000", "total_tax_amount": "800", "total_amount": "10800",
        "reason_codes_json": ["HUMAN_REVIEW_VLM_ROUTE", "MATCHED"],
    }
    assert check_approval_blockers(ok_inv) == []


def test_invoice_row_to_export_record_formats_cleanly() -> None:
    row = {
        "document_id": "INV-1", "invoice_series": "C26TAA", "invoice_number": "0001",
        "invoice_date": "2026-06-15", "seller_tax_id": "9999000001", "seller_name": "A",
        "po_reference": "PO-1", "currency": "VND", "subtotal_amount": 1000,
        "total_tax_amount": 80, "total_amount": 1080, "status": "approved",
        "match_status": "matched", "erp_draft_id": None, "reason_codes_json": ["MATCHED"],
        "extracted_json": {"line_items": [{"row_id": "1", "sku": {"normalized": "S1"}, "quantity": {"normalized": "2"}}]},
    }
    rec = invoice_row_to_export_record(row)
    assert rec["total_amount"] == "1080"
    assert rec["line_items"][0]["sku"] == "S1"
