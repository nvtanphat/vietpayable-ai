"""Unit tests for shared Phase 2 evaluation cohort, evidence, and taxonomy helpers."""

from __future__ import annotations

from document_ai.eval.error_analysis import (
    evidence_support_from_text,
    parse_kv_from_ocr_text,
    summarize_with_taxonomy,
)
from document_ai.metrics import evaluate_predictions


def test_parse_kv_and_evidence_support_vietnamese_invoice() -> None:
    text = (
        "Ký hiệu: C26TAA Số: 0000123 Ngày: 2026-06-15 "
        "Đơn vị bán hàng: Công ty TNHH Mẫu MST: 9999000034 "
        "Cộng tiền hàng (chưa thuế): 13.500.000 "
        "Tổng tiền thuế GTGT: 1.080.000 Tổng cộng tiền thanh toán: 14.580.000"
    )
    pred = parse_kv_from_ocr_text(text)
    assert pred["invoice_number"] == "0000123"
    assert pred["seller_tax_id"] == "9999000034"
    assert pred["total_amount"] == "14580000"
    ev = evidence_support_from_text(pred, text)
    assert ev["invoice_number"] is True
    assert ev["total_amount"] is True
    assert evidence_support_from_text({"total_amount": "99999999"}, text)["total_amount"] is False


def test_multiset_line_item_f1_penalizes_duplicates() -> None:
    gold = {
        "invoice_number": "001", "invoice_date": "2026-06-01", "seller_tax_id": "123",
        "subtotal_amount": "200", "total_tax_amount": "16", "total_amount": "216",
        "line_items": [
            {"sku": "A", "quantity": "1", "line_amount": "100"},
            {"sku": "A", "quantity": "1", "line_amount": "100"},
        ],
    }
    pred_missing_dup = {**gold, "line_items": [{"sku": "A", "quantity": "1", "line_amount": "100"}]}
    res = evaluate_predictions([{"gold": gold, "pred": pred_missing_dup}])
    assert res["line_item_f1"] < 1.0
    tax = summarize_with_taxonomy([{"channel": "digital", "stratum": "complex_tables", "gold": gold, "pred": pred_missing_dup}])
    assert "digital" in tax["by_channel"] and "complex_tables" in tax["by_stratum"]
