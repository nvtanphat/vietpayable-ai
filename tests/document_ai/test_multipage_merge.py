"""Unit tests for deterministic multi-page invoice merging and Vietnamese money parsing."""

from __future__ import annotations

from decimal import Decimal

from PIL import Image

from document_ai.multipage_merge import merge_page_extractions, parse_money_tolerant
from document_ai.page_pipeline import PageExtractionConfig, crop_vertical_bands, extract_document_page_aware


def test_parse_money_tolerant_accepts_canonical_and_vi_dots() -> None:
    assert parse_money_tolerant("50569428") == Decimal("50569428")
    assert parse_money_tolerant("50.569.428") == Decimal("50569428")
    assert parse_money_tolerant("1,500") == Decimal("1500")
    assert parse_money_tolerant("12,5") == Decimal("12.5")
    assert parse_money_tolerant(None) is None


def test_page_aware_splits_on_truncation_and_merges() -> None:
    img = Image.new("RGB", (800, 1200), (255, 255, 255))
    bands = crop_vertical_bands(img, num_bands=2, overlap_ratio=0.08)
    assert len(bands) == 2
    assert bands[0][0][3] > bands[1][0][1]

    seq = [
        {"parsed": {}, "schema_valid": False, "truncated": True, "output_tokens": 2048, "latency_ms": 100.0},
        {"parsed": {"invoice_number": "0000123", "line_items": [{"row_id": "1", "sku": "A", "line_amount": "100"}]}, "schema_valid": True, "truncated": False, "output_tokens": 80, "latency_ms": 50.0},
        {"parsed": {"subtotal_amount": "300", "line_items": [{"row_id": "1", "sku": "A", "line_amount": "100"}, {"row_id": "2", "sku": "B", "line_amount": "200"}]}, "schema_valid": True, "truncated": False, "output_tokens": 90, "latency_ms": 60.0},
    ]
    it = iter(seq)
    out = extract_document_page_aware([img], lambda *_: next(it), PageExtractionConfig(max_split_depth=1))
    assert out["schema_valid"] is True
    assert out["parsed"]["invoice_number"] == "0000123"
    assert len(out["parsed"]["line_items"]) == 2
    assert "DEDUPLICATED_BOUNDARY_ROWS:1" in out["merge_flags"]
    assert len(out["calls"]) == 3


def test_merge_page_extractions_combines_pages_and_deduplicates_boundary() -> None:
    p1 = {
        "invoice_number": "0000501",
        "invoice_date": "2026-06-10",
        "seller_tax_id": "9999000044",
        "subtotal_amount": None,
        "total_amount": None,
        "line_items": [
            {"row_id": "1", "sku": "BLT-0672", "line_amount": "18.685.000"},
            {"row_id": "2", "sku": "SNS-0768", "line_amount": "2.666.000"},
        ],
    }
    p2 = {
        "invoice_number": "0000501",
        "invoice_date": "2026-06-10",
        "seller_tax_id": "9999000044",
        "subtotal_amount": "24.017.000",
        "total_tax_amount": "1.921.360",
        "total_amount": "25.938.360",
        "line_items": [
            {"row_id": "2", "sku": "SNS-0768", "line_amount": "2666000"},
            {"row_id": "3", "sku": "FLT-1059", "line_amount": "2.666.000"},
        ],
    }
    merged = merge_page_extractions([p1, p2])
    assert len(merged["line_items"]) == 3
    assert merged["total_amount"] == "25.938.360"
    assert "DEDUPLICATED_BOUNDARY_ROWS:1" in merged["merge_flags"]
    assert "CROSS_PAGE_SUBTOTAL_MISMATCH" not in merged["merge_flags"]


def test_merge_flags_header_conflict_and_subtotal_mismatch() -> None:
    p1 = {"invoice_number": "0000010", "line_items": [{"row_id": "1", "sku": "A", "line_amount": "100"}]}
    p2 = {"invoice_number": "0000099", "subtotal_amount": "500", "line_items": [{"row_id": "2", "sku": "B", "line_amount": "200"}]}
    merged = merge_page_extractions([p1, p2])
    assert "CROSS_PAGE_CONFLICT:invoice_number" in merged["merge_flags"]
    assert "CROSS_PAGE_SUBTOTAL_MISMATCH" in merged["merge_flags"]


def test_merge_flags_row_id_gap() -> None:
    p1 = {"line_items": [{"row_id": "1", "sku": "A", "line_amount": "100"}]}
    p2 = {"line_items": [{"row_id": "3", "sku": "C", "line_amount": "300"}]}
    merged = merge_page_extractions([p1, p2])
    assert "ROW_ID_GAP:2" in merged["merge_flags"]
