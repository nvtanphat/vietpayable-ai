"""Leakage-free evidence verification, hybrid routing, and XML eval helpers."""

from __future__ import annotations

import time
from decimal import Decimal
from pathlib import Path
from typing import Any

from document_ai.calibration import ReliabilitySignals, evaluate_abstention
from document_ai.evidence_audit import (
    CRITICAL_FIELDS,
    VERIFIABLE_HEADER_FIELDS,
    FieldEvidenceResult,
    summarize_evidence,
    verify_pred_against_tokens,
    verify_xml_evidence,
)
from document_ai.ir import TextToken, extract_digital_pdf_ir
from document_ai.metrics import evaluate_predictions
from document_ai.metrics_schema import EXTRACTED_HEADER_FIELDS
from document_ai.ocr_evidence import extract_ocr_tokens_from_pages
from document_ai.pdf_extractor import extract_from_digital_pdf
from domain.financial import verify_invoice_arithmetic
from domain.xml_parser import parse_invoice_xml


def compute_doc_quality_score(images: list[Any]) -> float | None:
    """Derive normalized [0, 1] document image quality signal from OpenCV metrics."""
    if not images:
        return None
    import cv2
    import numpy as np

    from document_ai.preprocessing import assess_image_quality

    scores: list[float] = []
    for im in images:
        bgr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
        q = assess_image_quality(bgr)
        blur_s = min(1.0, q.blur_laplacian / 200.0)
        dyn_s = min(1.0, q.dynamic_range_p95_p5 / 180.0)
        skew_s = max(0.0, 1.0 - abs(q.estimated_skew_deg) / 15.0)
        scores.append(0.45 * blur_s + 0.35 * dyn_s + 0.20 * skew_s)
    return round(sum(scores) / len(scores), 4)


def pred_from_invoice_doc(doc: Any) -> dict[str, Any]:
    """Convert canonical InvoiceDocument to flat evaluation prediction dictionary."""
    out: dict[str, Any] = {}
    for f in ("invoice_form", "invoice_series", "invoice_number", "invoice_date", "currency", "po_reference", "seller_name", "seller_tax_id", "buyer_name", "buyer_tax_id", "subtotal_amount", "total_tax_amount", "total_amount"):
        node = getattr(doc, f, None)
        val = node.normalized if (node is not None and node.normalized is not None) else (node.raw if node is not None else None)
        out[f] = str(val) if val is not None else None
    out["line_items"] = [
        {
            "row_id": ln.row_id,
            "sku": str(ln.sku.normalized) if ln.sku.normalized is not None else None,
            "description": str(ln.description.normalized) if ln.description.normalized is not None else None,
            "uom": str(ln.uom.normalized) if ln.uom.normalized is not None else None,
            "quantity": str(ln.quantity.normalized) if ln.quantity.normalized is not None else None,
            "unit_price": str(ln.unit_price.normalized) if ln.unit_price.normalized is not None else None,
            "discount_rate": str(ln.discount_rate.normalized) if ln.discount_rate.normalized is not None else None,
            "discount_amount": str(ln.discount_amount.normalized) if ln.discount_amount.normalized is not None else None,
            "line_amount": str(ln.line_amount.normalized) if ln.line_amount.normalized is not None else None,
            "vat_rate": str(ln.vat_rate.normalized) if ln.vat_rate.normalized is not None else None,
            "vat_amount": str(ln.vat_amount.normalized) if ln.vat_amount.normalized is not None else None,
        }
        for ln in doc.line_items
    ]
    return out


def extract_independent_tokens(
    dd: Path,
    row: dict[str, Any],
    images: list[Any],
    ocr_cache_dir: Path | None = None,
) -> tuple[list[TextToken], float | None, str, float]:
    """Return strictly independent source tokens (PDF text layer or Tesseract OCR — ZERO annotations.json)."""
    t0 = time.perf_counter()
    if row["channel"] == "digital" and (dd / "invoice.pdf").is_file():
        ir = extract_digital_pdf_ir((dd / "invoice.pdf").read_bytes(), row["document_id"])
        toks = [t for p in ir.pages for t in p.tokens]
        if ir.pdf_text_trusted and toks:
            return toks, 1.0, "pdf_text", round((time.perf_counter() - t0) * 1000.0, 2)
    toks, mean_c, avail, ocr_ms = extract_ocr_tokens_from_pages(images, cache_dir=ocr_cache_dir)
    return toks, mean_c, ("tesseract_ocr" if avail else "unavailable"), ocr_ms


def build_reliability_decision(
    pred: dict[str, Any],
    ev_map: dict[str, FieldEvidenceResult],
    schema_valid: bool,
    ocr_conf: float | None,
    doc_quality: float | None,
    trusted_det: bool,
    po_match_ok: bool,
    arith_valid: bool,
    line_items_valid: bool,
    duplicate: bool = False,
    blocking_exc: bool = False,
) -> dict[str, Any]:
    """Compute honest heuristic reliability score and full-invoice auto-ready decision."""
    crit_ev = summarize_evidence(ev_map, critical_only=True)
    present_cnt = sum(1 for f in EXTRACTED_HEADER_FIELDS if pred.get(f) is not None and str(pred.get(f)).strip() != "")
    all_crit = all(pred.get(f) is not None and str(pred.get(f)).strip() != "" for f in CRITICAL_FIELDS)
    ev_ratio = crit_ev["evidence_accuracy"]
    sigs = ReliabilitySignals(
        ocr_confidence=ocr_conf,
        evidence_match_ratio=ev_ratio,
        schema_completeness=round(present_cnt / len(EXTRACTED_HEADER_FIELDS), 4),
        arithmetic_valid=arith_valid,
        schema_valid=schema_valid,
        line_items_valid=line_items_valid,
        all_critical_present=all_crit,
        duplicate_detected=duplicate,
        po_match_ok=po_match_ok,
        supported_xml_or_trusted_pdf=trusted_det,
        has_blocking_exception=blocking_exc,
        unsupported_critical_count=int(crit_ev["unsupported"]),
        doc_quality_score=doc_quality,
    )
    dec = evaluate_abstention(sigs)
    return {
        "reliability_score": dec.reliability_score,
        "reliability_kind": dec.reliability_kind,
        "auto_ready": dec.auto_ready,
        "extraction_ok": dec.extraction_ok,
        "validation_ok": dec.validation_ok,
        "veto_reasons": dec.veto_reasons,
        "evidence_summary_critical": crit_ev,
    }


def check_pred_arithmetic(pred: dict[str, Any]) -> tuple[bool, bool]:
    """Return (arithmetic_valid, line_items_valid) from parsed prediction JSON only."""
    from document_ai.multipage_merge import parse_money_tolerant

    sub = parse_money_tolerant(pred.get("subtotal_amount"))
    tax = parse_money_tolerant(pred.get("total_tax_amount"))
    tot = parse_money_tolerant(pred.get("total_amount"))
    lines = list(pred.get("line_items") or [])
    if not lines:
        return False, False
    line_sum = Decimal("0")
    lines_ok = True
    for ln in lines:
        qty = parse_money_tolerant(ln.get("quantity"))
        price = parse_money_tolerant(ln.get("unit_price"))
        amt = parse_money_tolerant(ln.get("line_amount"))
        if qty is None or price is None or amt is None:
            lines_ok = False
            continue
        disc = parse_money_tolerant(ln.get("discount_amount")) or Decimal("0")
        if abs((qty * price - disc) - amt) > Decimal("2") and disc == 0:
            lines_ok = False
        line_sum += amt
    flags = [str(x) for x in pred.get("merge_flags", [])]
    if any(f.startswith("ROW_ID_GAP:") for f in flags):
        lines_ok = False
    math_ok = sub is not None and tax is not None and tot is not None and abs((sub + tax) - tot) <= Decimal("1") and abs(line_sum - sub) <= Decimal("2")
    return math_ok, lines_ok


def eval_hybrid_digital_pdf(dd: Path, row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, FieldEvidenceResult], bool, bool, float] | None:
    """Run deterministic Digital PDF IR with REAL per-field token evidence verification."""
    pdf_path = dd / "invoice.pdf"
    if row["channel"] != "digital" or not pdf_path.is_file():
        return None
    t0 = time.perf_counter()
    doc, ir = extract_from_digital_pdf(pdf_path.read_bytes(), row["document_id"])
    if not ir.pdf_text_trusted:
        return None
    fin = verify_invoice_arithmetic(doc)
    pred = pred_from_invoice_doc(doc)
    toks = [t for p in ir.pages for t in p.tokens]
    ev_map = verify_pred_against_tokens(pred, toks, "pdf_text", VERIFIABLE_HEADER_FIELDS)
    lines_ok = bool(doc.line_items) and not any(f.startswith(("LINE_MISSING_NUMERIC", "LINE_ARITHMETIC_MISMATCH")) for f in fin.flags)
    return pred, ev_map, fin.valid, lines_ok, round((time.perf_counter() - t0) * 1000.0, 2)


def run_xml_deterministic_eval(data_root: Path, rows: list[dict[str, Any]], gold_fn: Any) -> dict[str, Any]:
    """Evaluate XML deterministic route separately with real XPath evidence checks."""
    recs: list[dict[str, Any]] = []
    for row in rows:
        dd = data_root / row["split"] / row["document_id"]
        xml_p = dd / "invoice.xml"
        if not xml_p.is_file():
            continue
        raw = xml_p.read_bytes()
        doc = parse_invoice_xml(raw, row["document_id"])
        pred = pred_from_invoice_doc(doc)
        ev_map = verify_xml_evidence(raw, pred)
        recs.append({
            "document_id": row["document_id"],
            "channel": "xml",
            "stratum": row["stratum"],
            "gold": gold_fn(dd),
            "pred": pred,
            "schema_valid": True,
            "evidence_supported": {k: v.supported for k, v in ev_map.items()},
        })
    return {"route": "xml_deterministic", "documents": len(recs), "metrics": evaluate_predictions(recs)}
