"""Unit tests for strictly unclipped page/band SFT training sample slicing."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from document_ai.eval.sft_segments import build_band_sft_examples


def _rect(y0: float, y1: float) -> list[list[float]]:
    return [[10.0, y0], [100.0, y0], [100.0, y1], [10.0, y1]]


def test_build_band_sft_examples_excludes_clipped_rows_and_hidden_totals(tmp_path: Path) -> None:
    Image.new("RGB", (800, 1000), (255, 255, 255)).save(tmp_path / "p1.png")
    Image.new("RGB", (800, 1000), (255, 255, 255)).save(tmp_path / "p2.png")
    anns = {
        "fields": [
            {"field": "invoice_number", "page": 1, "polygon": _rect(20, 40)},
            {"field": "invoice_series", "page": 1, "polygon": _rect(20, 40)},
            {"field": "invoice_date", "page": 1, "polygon": _rect(45, 65)},
            {"field": "seller_tax_id", "page": 1, "polygon": _rect(70, 90)},
            {"field": "seller_name", "page": 1, "polygon": _rect(70, 90)},
            {"field": "buyer_tax_id", "page": 1, "polygon": _rect(100, 120)},
            # Row 1 sits cleanly inside band 1 (0..580).
            {"field": "line.1.row_id", "page": 1, "polygon": _rect(200, 220)},
            {"field": "line.1.sku", "page": 1, "polygon": _rect(200, 220)},
            {"field": "line.1.line_amount", "page": 1, "polygon": _rect(200, 220)},
            # Row 2 straddles the band-1 bottom boundary (570..590) -> excluded from band 1, kept in band 2 (420..1000).
            {"field": "line.2.row_id", "page": 1, "polygon": _rect(570, 590)},
            {"field": "line.2.sku", "page": 1, "polygon": _rect(570, 590)},
            {"field": "line.2.line_amount", "page": 1, "polygon": _rect(570, 590)},
            # Row 3 & totals live on page 2.
            {"field": "line.3.row_id", "page": 2, "polygon": _rect(100, 120)},
            {"field": "line.3.sku", "page": 2, "polygon": _rect(100, 120)},
            {"field": "line.3.line_amount", "page": 2, "polygon": _rect(100, 120)},
            {"field": "subtotal_amount", "page": 2, "polygon": _rect(300, 320)},
            {"field": "total_tax_amount", "page": 2, "polygon": _rect(330, 350)},
            {"field": "total_amount", "page": 2, "polygon": _rect(360, 380)},
        ]
    }
    (tmp_path / "annotations.json").write_text(json.dumps(anns), encoding="utf-8")
    canon = {
        "invoice_number": "0000123",
        "invoice_series": "C26TAA",
        "invoice_date": "2026-06-10",
        "po_reference": None,
        "seller": {"tax_id": "9999000001", "name": "Seller"},
        "buyer": {"tax_id": "9998000001"},
        "subtotal_amount": "300",
        "total_tax_amount": "24",
        "total_amount": "324",
        "line_items": [
            {"row_id": "1", "sku": "A", "description": "d1", "uom": "cai", "quantity": "1", "unit_price": "100", "line_amount": "100", "vat_rate": "0.08"},
            {"row_id": "2", "sku": "B", "description": "d2", "uom": "cai", "quantity": "1", "unit_price": "100", "line_amount": "100", "vat_rate": "0.08"},
            {"row_id": "3", "sku": "C", "description": "d3", "uom": "cai", "quantity": "1", "unit_price": "100", "line_amount": "100", "vat_rate": "0.08"},
        ],
    }
    examples = build_band_sft_examples(tmp_path, ["p1.png", "p2.png"], canon, bands_for_page_1=2, overlap_ratio=0.08)
    assert len(examples) == 3
    band1 = json.loads(examples[0][2])
    band2 = json.loads(examples[1][2])
    page2 = json.loads(examples[2][2])
    assert band1["invoice_number"] == "0000123"
    assert band1["total_amount"] is None
    assert [ln["row_id"] for ln in band1["line_items"]] == ["1"]
    assert band2["invoice_number"] is None
    assert [ln["row_id"] for ln in band2["line_items"]] == ["2"]
    assert page2["total_amount"] == "324"
    assert [ln["row_id"] for ln in page2["line_items"]] == ["3"]
