"""Unit tests for Phase E detailed evaluator (CI, cell accuracy, taxonomy, risk-coverage)."""

from __future__ import annotations

from pathlib import Path

from document_ai.eval.detailed_report import build_detailed_eval_report, wilson_ci
from document_ai.eval.merge_eval_shards import merge_eval_jsonl_files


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


def test_merge_eval_jsonl_files_deduplicates_and_merges_hybrid(tmp_path: Path) -> None:
    import json

    good_line = {"row_id": "1", "sku": "BRG-1", "quantity": "2", "unit_price": "100", "line_amount": "200", "vat_rate": "0.08"}
    gold = {
        "invoice_number": "0001", "invoice_date": "2026-06-01", "seller_tax_id": "9999000001",
        "subtotal_amount": "200", "total_tax_amount": "16", "total_amount": "216", "line_items": [good_line],
    }
    r1 = {"document_id": "D1", "channel": "digital", "stratum": "standard_electronic", "gold": gold, "pred": gold, "latency_ms": 100.0, "schema_valid": True, "confidence": 0.99, "auto_ready": True}
    r2 = {"document_id": "D2", "channel": "photo", "stratum": "phone_photos", "gold": gold, "pred": gold, "latency_ms": 200.0, "schema_valid": True, "confidence": 0.96, "auto_ready": False}
    s0, s1 = tmp_path / "s0.jsonl", tmp_path / "s1.jsonl"
    h0, h1 = tmp_path / "h0.jsonl", tmp_path / "h1.jsonl"
    s0.write_text(json.dumps(r1) + "\n", encoding="utf-8")
    s1.write_text(json.dumps(r1) + "\n" + json.dumps(r2) + "\n", encoding="utf-8")
    h0.write_text(json.dumps(r1) + "\n", encoding="utf-8")
    h1.write_text(json.dumps(r2) + "\n", encoding="utf-8")
    out = tmp_path / "merged.json"
    rep = merge_eval_jsonl_files([s0, s1], out, "dev", hybrid_files=[h0, h1])
    assert rep["documents"] == 2
    assert rep["hybrid_pipeline"]["risk_coverage_all"]["auto_ready_count"] == 1
    assert out.with_suffix(".sha256").is_file()
