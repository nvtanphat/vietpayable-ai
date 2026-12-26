"""Negative leakage, full-schema metric, spatial evidence, and safe auto-ready tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from document_ai.calibration import ReliabilitySignals, evaluate_abstention, fit_temperature_on_dev
from document_ai.eval.eval_helpers import extract_independent_tokens
from document_ai.eval.sft_trainer import _doc_source_text
from document_ai.evidence_audit import summarize_evidence, verify_pred_against_tokens, verify_xml_evidence
from document_ai.ir import TextToken
from document_ai.metrics import evaluate_predictions


def test_no_ground_truth_leakage_from_annotations_json(tmp_path: Path) -> None:
    """Deleting or poisoning annotations.json must NEVER affect source text or evidence tokens."""
    img = Image.new("RGB", (64, 64), "white")
    img.save(tmp_path / "page_01.png")
    (tmp_path / "annotations.json").write_text(
        json.dumps({"fields": [{"field": "invoice_number", "text": "POISON_GT_999999"}]}),
        encoding="utf-8",
    )
    row = {"document_id": "PHOTO-001", "channel": "photo", "pages": ["page_01.png"]}
    assert _doc_source_text(tmp_path, row) == ""
    toks, _, src_kind, _ = extract_independent_tokens(tmp_path, row, [img], ocr_cache_dir=tmp_path / "cache")
    assert all("POISON_GT_999999" not in t.text for t in toks)
    assert src_kind in ("tesseract_ocr", "unavailable")


def test_full_schema_metrics_catch_non_critical_and_line_col_errors() -> None:
    """Changing unit_price, vat_rate, uom, or invoice_series must reduce full-schema scores."""
    gold: dict[str, Any] = {
        "invoice_form": "1", "invoice_series": "C26TAA", "invoice_number": "0000123",
        "invoice_date": "2026-06-15", "currency": "VND", "po_reference": "PO-01",
        "seller_name": "Cong ty A", "seller_tax_id": "9999000001",
        "buyer_name": "Cong ty B", "buyer_tax_id": "9998000001",
        "subtotal_amount": "100000", "total_tax_amount": "8000", "total_amount": "108000",
        "line_items": [{
            "row_id": "1", "sku": "SKU-1", "description": "Bolt", "uom": "cai",
            "quantity": "10", "unit_price": "10000", "discount_rate": "0",
            "discount_amount": "0", "line_amount": "100000", "vat_rate": "0.08", "vat_amount": "8000",
        }],
    }
    pred = {
        **gold,
        "invoice_series": "C26TZZ",
        "line_items": [{**gold["line_items"][0], "unit_price": "999900", "vat_rate": "0.10", "uom": "hop"}],
    }
    ev = evaluate_predictions([{"gold": gold, "pred": pred, "schema_valid": True, "evidence_supported": {}}])
    # Legacy 3-col ignores unit_price/vat_rate/uom; new full-column line_item_f1 catches them!
    assert ev["critical_em_macro"] == 1.0
    assert ev["full_extracted_header"]["f1"] < 1.0
    assert ev["legacy_3col_line_item_f1"] == 1.0
    assert ev["line_item_f1"] == 0.0
    assert ev["doc_em_full_extracted_schema"] == 0.0


def test_type_specific_tolerances_for_qty_vs_money() -> None:
    """Quantity uses 0.001 tolerance; monetary amounts use 1 VND tolerance."""
    gold = {
        "invoice_number": "0001", "invoice_date": "2026-06-15", "seller_tax_id": "9999000001",
        "subtotal_amount": "10000", "total_tax_amount": "800", "total_amount": "10800",
        "line_items": [{"row_id": "1", "sku": "A", "description": "X", "uom": "cai", "quantity": "1.000", "unit_price": "10000", "line_amount": "10000", "vat_rate": "0.08"}],
    }
    bad_qty = {**gold, "line_items": [{**gold["line_items"][0], "quantity": "1.500"}]}
    ev = evaluate_predictions([{"gold": gold, "pred": bad_qty, "schema_valid": True, "evidence_supported": {}}])
    assert ev["line_item_f1"] == 0.0
    ok_vnd = {**gold, "total_amount": "10801"}
    ev2 = evaluate_predictions([{"gold": gold, "pred": ok_vnd, "schema_valid": True, "evidence_supported": {}}])
    assert ev2["critical_em_macro"] == 1.0


def test_spatial_token_evidence_and_xml_xpath_verification() -> None:
    """Evidence audit returns page/polygon for PDF/OCR tokens and XPath for XML."""
    toks = [
        TextToken("t1", 1, "0000123", [[10, 10], [50, 10], [50, 20], [10, 20]], 0.94, "tesseract_ocr"),
        TextToken("t2", 1, "14.580.000", [[60, 10], [120, 10], [120, 20], [60, 20]], 0.92, "tesseract_ocr"),
    ]
    ev = verify_pred_against_tokens({"invoice_number": "0000123", "total_amount": "14580000", "seller_tax_id": "8888888888"}, toks, "tesseract_ocr")
    assert ev["invoice_number"].status == "verified_spatial"
    assert ev["invoice_number"].polygon is not None
    assert ev["total_amount"].supported is True
    assert ev["seller_tax_id"].status == "unverified"
    assert summarize_evidence(ev)["unsupported"] == 1

    xml_b = (
        b'<?xml version="1.0" encoding="UTF-8"?><HDon xmlns="urn:vietpayable:synthetic-einvoice:2.1.1"><DLHDon>'
        b'<TTChung><PBan>2.1.1</PBan><KHMSHDon>1</KHMSHDon><KHHDon>C26TAA</KHHDon><SHDon>0000123</SHDon><NLap>2026-06-15</NLap><DVTTe>VND</DVTTe></TTChung>'
        b'<NDHDon><NBan><Ten>A</Ten><MST>9999000001</MST></NBan><NMua><Ten>B</Ten><MST>9998000001</MST></NMua>'
        b'<DSHHDVu/><TToan><TgTCThue>100</TgTCThue><TgTThue>8</TgTThue><TgTTTBSo>108</TgTTTBSo></TToan></NDHDon></DLHDon></HDon>'
    )
    xev = verify_xml_evidence(xml_b, {"invoice_number": "0000123", "total_amount": "999"})
    assert xev["invoice_number"].status == "verified_xml"
    assert xev["invoice_number"].xml_path == "/HDon/DLHDon/TTChung/SHDon"
    assert xev["total_amount"].supported is False


def test_safe_auto_ready_requires_all_mandatory_checks() -> None:
    """Auto-ready must fail closed on missing PO match, duplicates, bad lines, or VLM route."""
    base = ReliabilitySignals(
        ocr_confidence=0.99, evidence_match_ratio=1.0, schema_completeness=1.0,
        arithmetic_valid=True, schema_valid=True, line_items_valid=True, all_critical_present=True,
        duplicate_detected=False, po_match_ok=True, supported_xml_or_trusted_pdf=True,
        has_blocking_exception=False, unsupported_critical_count=0,
    )
    dec_ok = evaluate_abstention(base)
    assert dec_ok.auto_ready is True
    assert dec_ok.reliability_kind == "heuristic"
    assert dec_ok.calibrated_prob_correct is None
    for kwargs in (
        {"po_match_ok": False},
        {"duplicate_detected": True},
        {"line_items_valid": False},
        {"all_critical_present": False},
        {"evidence_match_ratio": None},
        {"supported_xml_or_trusted_pdf": False},
    ):
        d = evaluate_abstention(ReliabilitySignals(**{**base.__dict__, **kwargs}))
        assert d.auto_ready is False
    temp = fit_temperature_on_dev([0.95, 0.90, 0.40, 0.30], [1, 1, 0, 0])
    assert 0.5 <= temp <= 5.0


def test_full_canonical_duplicate_rows_does_not_flag_legit_repeats() -> None:
    """Legitimate repeated rows missing full-only columns must not count as duplicate_rows."""
    base_row = {
        "row_id": "1", "sku": "SKU-1", "description": "Bolt", "uom": "cai",
        "quantity": "10", "unit_price": "10000", "line_amount": "100000", "vat_rate": "0.08",
    }
    gold = {
        "invoice_number": "0001", "invoice_date": "2026-06-15", "seller_tax_id": "9999000001",
        "subtotal_amount": "200000", "total_tax_amount": "16000", "total_amount": "216000",
        "line_items": [
            {**base_row, "discount_rate": "0", "discount_amount": "0", "vat_amount": "8000"},
            {**base_row, "row_id": "2", "discount_rate": "0", "discount_amount": "0", "vat_amount": "8000"},
        ],
    }
    pred = {**gold, "line_items": [base_row, {**base_row, "row_id": "2"}]}
    ev = evaluate_predictions([{"gold": gold, "pred": pred, "schema_valid": True, "evidence_supported": {}}])
    assert ev["line_item_extracted_detail"]["duplicate_rows"] == 0
    assert ev["line_item_full_canonical_detail"]["duplicate_rows"] == 0


def test_ocr_punctuation_and_split_id_matching_strict() -> None:
    """OCR punctuation/splits match exact IDs, while wrong digits are rejected."""
    toks = [
        TextToken("t1", 1, "Số:0002005,", [[10, 10], [80, 10], [80, 22], [10, 22]], 0.9, "tesseract_ocr"),
        TextToken("t2", 1, "PO-", [[10, 30], [35, 30], [35, 42], [10, 42]], 0.88, "tesseract_ocr"),
        TextToken("t3", 1, "00876", [[36, 30], [75, 30], [75, 42], [36, 42]], 0.91, "tesseract_ocr"),
    ]
    ev = verify_pred_against_tokens(
        {"invoice_number": "0002005", "po_reference": "PO-00876", "seller_tax_id": "0002006"},
        toks,
        "tesseract_ocr",
        ("invoice_number", "po_reference", "seller_tax_id"),
    )
    assert ev["invoice_number"].supported is True
    assert ev["po_reference"].supported is True
    assert ev["seller_tax_id"].supported is False


def test_risk_coverage_counts_full_schema_false_accepts() -> None:
    """A non-critical header error on an auto-ready doc must count as full-schema FA."""
    from document_ai.eval.detailed_report import compute_risk_coverage

    gold = {
        "invoice_series": "C26TAA", "invoice_number": "0001", "invoice_date": "2026-06-15",
        "seller_tax_id": "9999000001", "subtotal_amount": "10000", "total_tax_amount": "800",
        "total_amount": "10800",
        "line_items": [{"row_id": "1", "sku": "A", "description": "X", "uom": "cai", "quantity": "1", "unit_price": "10000", "line_amount": "10000", "vat_rate": "0.08"}],
    }
    rec = {
        "gold": gold, "pred": {**gold, "invoice_series": "C26TZZ"},
        "schema_valid": True, "evidence_supported": {},
        "auto_ready": True, "reliability_score": 0.98, "reliability_kind": "heuristic",
    }
    rc = compute_risk_coverage([rec])
    assert rc["auto_ready_false_accepts"] == 1
    assert rc["auto_ready_critical_false_accepts"] == 0
