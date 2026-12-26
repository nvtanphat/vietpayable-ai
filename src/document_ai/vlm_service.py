"""Warm Qwen3-VL worker service wrapper with independent OCR evidence grounding."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

from document_ai.eval.eval_helpers import compute_doc_quality_score
from document_ai.evidence_audit import (
    FieldEvidenceResult,
    verify_pred_against_tokens,
)
from document_ai.multipage_merge import parse_money_tolerant
from document_ai.ocr_evidence import extract_ocr_tokens_from_pages
from document_ai.page_pipeline import PageExtractionConfig, extract_document_page_aware
from document_ai.vlm_adapter import infer_qwen_vl, load_qwen_vl
from domain.config import RuntimeSettings, load_yaml
from domain.contracts import (
    DocumentRoute,
    EvidenceSpan,
    ExtractedField,
    FieldProvenance,
    FieldStatus,
    InvoiceDocument,
    LineItemRecord,
)
from domain.values import normalize_identifier, normalize_text_nfc, normalize_uom

_MODEL_CACHE: dict[tuple[str, str, int], tuple[Any, Any]] = {}


def _get_warm_model(repo_id: str, adapter_dir: str, max_pixels: int) -> tuple[Any, Any]:
    key = (repo_id, adapter_dir, max_pixels)
    if key not in _MODEL_CACHE:
        model, processor, _ = load_qwen_vl(
            repo_id, max_pixels=max_pixels, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True,
        )
        _MODEL_CACHE[key] = (model, processor)
    return _MODEL_CACHE[key]


def _render_input_pages(content: bytes, filename: str) -> list[Image.Image]:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(content)
        try:
            return [doc[i].render(scale=150.0 / 72.0).to_pil().convert("RGB") for i in range(len(doc))]
        finally:
            doc.close()
    import cv2
    import numpy as np

    from document_ai.preprocessing import adaptive_preprocess

    im = Image.open(BytesIO(content)).convert("RGB")
    bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
    # Match eval preprocessing: INTER_CUBIC deskew only, no CLAHE on clean white backgrounds.
    return [Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr, allow_clahe=False).image_bgr, cv2.COLOR_BGR2RGB))]


def _span_from_ev(ev: FieldEvidenceResult | None) -> EvidenceSpan:
    if ev is None:
        return EvidenceSpan()
    return EvidenceSpan(page=ev.page, polygon=ev.polygon, xml_path=ev.xml_path, token_ids=ev.token_ids, snippet=ev.status)


def _str_field(val: Any, ev: FieldEvidenceResult | None = None) -> ExtractedField:
    if val is None or str(val).strip() == "":
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED, evidence=_span_from_ev(ev))
    raw = normalize_text_nfc(str(val))
    return ExtractedField(
        raw=raw, normalized=normalize_identifier(raw), status=FieldStatus.PRESENT,
        provenance=FieldProvenance.OBSERVED, evidence=_span_from_ev(ev),
        confidence=ev.confidence if ev is not None else None,
    )


def _money_field(val: Any, ev: FieldEvidenceResult | None = None) -> ExtractedField:
    if val is None or str(val).strip() == "":
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED, evidence=_span_from_ev(ev))
    raw = normalize_text_nfc(str(val))
    dec = parse_money_tolerant(raw)
    return ExtractedField(
        raw=raw, normalized=dec, status=FieldStatus.PRESENT if dec is not None else FieldStatus.UNREADABLE,
        provenance=FieldProvenance.OBSERVED, evidence=_span_from_ev(ev),
        confidence=ev.confidence if (dec is not None and ev is not None) else None,
    )


def _rate_field(val: Any) -> ExtractedField:
    if val is None or str(val).strip() == "":
        return ExtractedField(status=FieldStatus.MISSING, provenance=FieldProvenance.OBSERVED)
    raw = str(val).strip()
    is_pct = raw.endswith("%")
    dec = parse_money_tolerant(raw.rstrip("%"))
    if dec is not None and (is_pct or dec > Decimal("1")):
        dec = dec / Decimal("100")
    return ExtractedField(
        raw=raw, normalized=dec, status=FieldStatus.PRESENT if dec is not None else FieldStatus.UNREADABLE,
        provenance=FieldProvenance.OBSERVED, confidence=None,
    )


def extract_with_configured_vlm(
    content: bytes,
    filename: str,
    document_id: str,
    settings: RuntimeSettings,
) -> tuple[InvoiceDocument, list[str], dict[str, Any]]:
    """Run real merged-FP16 Qwen3-VL extraction and verify evidence via independent OCR tokens."""
    mcfg = load_yaml("configs/models.yaml")
    model_key = settings.active_model_key or "qwen3_vl_4b"
    repo_id = next(str(c["repo_id"]) for c in mcfg["candidates"] if c["key"] == model_key)
    max_pixels = int(settings.model_max_pixels)
    max_tok = int(settings.model_max_new_tokens)

    model, processor = _get_warm_model(repo_id, settings.vlm_adapter_dir, max_pixels)
    pages = _render_input_pages(content, filename)
    doc_quality = compute_doc_quality_score(pages)
    is_img = Path(filename).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
    ocr_toks, ocr_conf, ocr_avail, ocr_ms = extract_ocr_tokens_from_pages(pages, cache_dir=Path("/tmp/vp_ocr_cache"))

    def infer_fn(imgs: list[Image.Image], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    cfg = PageExtractionConfig(
        max_pixels=1_572_864 if is_img else max_pixels,
        single_pass_max_tokens=max_tok,
        segment_max_tokens=max(2560, max_tok),
        overlap_ratio=0.08,
    )
    out = extract_document_page_aware(pages, infer_fn, cfg, proactive_multipage_bands=2)
    pred = out["parsed"]
    src_kind = "tesseract_ocr" if ocr_avail else "unavailable"
    ev_map = verify_pred_against_tokens(pred, ocr_toks, src_kind)

    lines: list[LineItemRecord] = []
    for idx, ln in enumerate(pred.get("line_items") or [], start=1):
        if not isinstance(ln, dict):
            continue
        uom_raw = ln.get("uom")
        lines.append(LineItemRecord(
            row_id=str(ln.get("row_id") or idx), page=1,
            sku=_str_field(ln.get("sku")), description=_str_field(ln.get("description")),
            uom=ExtractedField(raw=str(uom_raw) if uom_raw else None, normalized=normalize_uom(str(uom_raw)) if uom_raw else None, status=FieldStatus.PRESENT if uom_raw else FieldStatus.MISSING),
            quantity=_money_field(ln.get("quantity")), unit_price=_money_field(ln.get("unit_price")),
            line_amount=_money_field(ln.get("line_amount")), vat_rate=_rate_field(ln.get("vat_rate")),
        ))

    flags = list(out.get("merge_flags", []))
    if not out.get("schema_valid"):
        flags.append("INVALID_SCHEMA")
    if not ocr_avail:
        flags.append("OCR_EVIDENCE_ENGINE_UNAVAILABLE")
    doc = InvoiceDocument(
        document_id=document_id,
        route=DocumentRoute.PHOTO if is_img else DocumentRoute.SCAN,
        invoice_number=_str_field(pred.get("invoice_number"), ev_map.get("invoice_number")),
        invoice_series=_str_field(pred.get("invoice_series"), ev_map.get("invoice_series")),
        invoice_date=_str_field(pred.get("invoice_date"), ev_map.get("invoice_date")),
        po_reference=_str_field(pred.get("po_reference"), ev_map.get("po_reference")),
        seller_name=_str_field(pred.get("seller_name"), ev_map.get("seller_name")),
        seller_tax_id=_str_field(pred.get("seller_tax_id"), ev_map.get("seller_tax_id")),
        buyer_tax_id=_str_field(pred.get("buyer_tax_id"), ev_map.get("buyer_tax_id")),
        subtotal_amount=_money_field(pred.get("subtotal_amount"), ev_map.get("subtotal_amount")),
        total_tax_amount=_money_field(pred.get("total_tax_amount"), ev_map.get("total_tax_amount")),
        total_amount=_money_field(pred.get("total_amount"), ev_map.get("total_amount")),
        line_items=lines,
        validation_flags=sorted(set(flags)),
    )
    meta = {
        "schema_valid": bool(out.get("schema_valid")),
        "latency_ms": float(out.get("latency_ms", 0.0)),
        "ocr_ms": ocr_ms,
        "ocr_source": src_kind,
        "ocr_mean_confidence": ocr_conf,
        "doc_quality_score": doc_quality,
        "evidence_map": {k: v.to_dict() for k, v in ev_map.items()},
        "evidence_results": ev_map,
        "calls": out.get("calls", []),
        "page_count": len(pages),
    }
    return doc, flags, meta
