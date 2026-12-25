"""Unit tests for Phase E detailed evaluator (CI, cell accuracy, taxonomy, risk-coverage)."""

from __future__ import annotations

from document_ai.eval.detailed_report import build_detailed_eval_report, wilson_ci


def test_wilson_ci_and_detailed_report_metrics() -> None:
    lo, hi = wilson_ci(17, 20)
    assert 0.6 <= lo < 0.85 < hi <= 0.98

    good_line = {"row_id": "1", "sku": "BRG-1", "quantity": "2", "unit_price": "100", "line_amount": "200", "vat_rate": "0.08"}
    good_gold = {
        "invoice_number": "0001", "invoice_date": "2026-06-01", "seller_tax_id": "9999000001",
        "subtotal_amount": "200", "total_tax_amount": "16", "total_amount": "216",
        "line_items": [good_line],
    }
    records = [
        {
            "document_id": "D1", "channel": "scan", "stratum": "low_quality_scans", "layout_family": "LF01",
            "gold": good_gold, "pred": good_gold, "schema_valid": True, "truncated": False,
            "evidence_supported": dict.fromkeys(("invoice_number", "invoice_date", "seller_tax_id", "subtotal_amount", "total_tax_amount", "total_amount"), True),
            "confidence": 0.98, "auto_ready": True, "page_count": 1,
        },
        {
            "document_id": "D2", "channel": "photo", "stratum": "phone_photos", "layout_family": "LF02",
            "gold": good_gold, "pred": {**good_gold, "total_amount": "999", "line_items": []},
            "schema_valid": False, "truncated": True,
            "evidence_supported": {"total_amount": False},
            "confidence": 0.40, "auto_ready": False, "page_count": 2,
        },
    ]
    rep = build_detailed_eval_report(records)
    assert rep["overall"]["documents"] == 2
    assert rep["schema_validity_rate"] == 0.5
    assert rep["financial_consistency_rate"] == 0.5
    assert rep["cell_accuracy"]["sku"] == 0.5
    assert rep["error_taxonomy_doc_counts"]["output_truncation"] == 1
    assert rep["error_taxonomy_doc_counts"]["unsupported_or_hallucinated_field"] == 1
    assert rep["risk_coverage_scan_photo"]["auto_ready_coverage"] == 0.5
    assert rep["risk_coverage_scan_photo"]["auto_ready_false_accepts"] == 0
