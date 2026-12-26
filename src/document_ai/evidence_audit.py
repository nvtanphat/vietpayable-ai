"""Independent source-traceable evidence verification for XML, PDF, and scan/photo routes."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from decimal import Decimal
from typing import Any

from document_ai.ir import TextToken
from domain.config import load_yaml
from domain.values import normalize_identifier, normalize_text_nfc, parse_decimal_locale, strip_diacritics

CRITICAL_FIELDS = (
    "invoice_number",
    "invoice_date",
    "seller_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
VERIFIABLE_HEADER_FIELDS = (
    "invoice_series",
    "invoice_number",
    "invoice_date",
    "po_reference",
    "seller_tax_id",
    "seller_name",
    "buyer_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
_NUMERIC_FIELDS = {"subtotal_amount", "total_tax_amount", "total_amount"}
_ID_FIELDS = {"invoice_number", "invoice_series", "seller_tax_id", "buyer_tax_id", "po_reference", "sku"}


@dataclass(frozen=True)
class FieldEvidenceResult:
    field: str
    status: str  # verified_spatial | verified_xml | unverified | missing
    supported: bool
    source_kind: str  # xml_path | pdf_text | tesseract_ocr | unavailable
    page: int | None = None
    polygon: list[list[float]] | None = None
    xml_path: str | None = None
    token_ids: list[str] = dc_field(default_factory=list)
    confidence: float | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "status": self.status,
            "supported": self.supported,
            "source_kind": self.source_kind,
            "page": self.page,
            "polygon": self.polygon,
            "xml_path": self.xml_path,
            "token_ids": self.token_ids,
            "confidence": self.confidence,
            "reason": self.reason,
        }


def _union_poly(tokens: list[TextToken]) -> list[list[float]]:
    xs = [p[0] for t in tokens for p in t.polygon]
    ys = [p[1] for t in tokens for p in t.polygon]
    return [
        [round(min(xs), 2), round(min(ys), 2)],
        [round(max(xs), 2), round(min(ys), 2)],
        [round(max(xs), 2), round(max(ys), 2)],
        [round(min(xs), 2), round(max(ys), 2)],
    ]


def _parse_money(raw: str) -> Decimal | None:
    cleaned = normalize_text_nfc(raw).strip().rstrip("%").strip()
    if not cleaned:
        return None
    for loc in ("vi", "en"):
        try:
            return parse_decimal_locale(cleaned, locale=loc)
        except ValueError:
            continue
    return None


def _compact_digits(text: str) -> str:
    return "".join(ch for ch in normalize_text_nfc(text) if ch.isalnum())


def _strip_ocr_id(raw: str) -> str:
    """Strip OCR-glued outer punctuation and short label prefixes without altering digits."""
    s = normalize_identifier(raw).strip(".,:;()[]{}\"'`|")
    for prefix in ("Số:", "So:", "KH:", "Kýhiệu:", "PO:", "MST:", "No:"):
        if s.lower().startswith(prefix.lower()):
            s = s[len(prefix) :].strip(".,:;()[]{}\"'`| ")
    return s


def _match_single_token(field_name: str, pred_val: str, tok_text: str) -> bool:
    if field_name in _NUMERIC_FIELDS:
        pn, tn = _parse_money(pred_val), _parse_money(tok_text)
        return pn is not None and tn is not None and abs(pn - tn) <= Decimal("1")
    if field_name in _ID_FIELDS:
        return normalize_identifier(pred_val) == _strip_ocr_id(tok_text)
    if field_name == "invoice_date":
        return normalize_text_nfc(pred_val) in normalize_text_nfc(tok_text)
    return _compact_digits(pred_val).lower() == _compact_digits(tok_text).lower()


def _match_adjacent_id(pred_val: str, tokens: list[TextToken]) -> list[TextToken]:
    """Match IDs split across 2 adjacent OCR tokens on the same page (e.g. 'PO-' + '00876')."""
    target = normalize_identifier(pred_val)
    by_page: dict[int, list[TextToken]] = {}
    for t in tokens:
        by_page.setdefault(t.page, []).append(t)
    for page_toks in by_page.values():
        for i in range(len(page_toks) - 1):
            a, b = _strip_ocr_id(page_toks[i].text), _strip_ocr_id(page_toks[i + 1].text)
            if a and b and (a + b) == target:
                return [page_toks[i], page_toks[i + 1]]
    return []


def _match_token_span(pred_val: str, tokens: list[TextToken], min_ratio: float) -> list[TextToken]:
    """Match multi-word fields (e.g. seller_name) against contiguous OCR/PDF tokens."""
    words = [strip_diacritics(w).lower() for w in normalize_text_nfc(pred_val).split() if len(w) >= 2]
    if not words:
        return []
    win = max(len(words), 1)
    by_page: dict[int, list[TextToken]] = {}
    for t in tokens:
        by_page.setdefault(t.page, []).append(t)
    for page_toks in by_page.values():
        norm_toks = [strip_diacritics(t.text).lower() for t in page_toks]
        for start in range(len(page_toks)):
            chunk = page_toks[start : start + win + 2]
            joined = " ".join(norm_toks[start : start + win + 2])
            hits = sum(1 for w in words if w in joined)
            if hits / len(words) >= min_ratio:
                return chunk[:win]
    return []


def verify_pred_against_tokens(
    pred: dict[str, Any],
    tokens: list[TextToken],
    source_kind: str,
    fields: tuple[str, ...] = VERIFIABLE_HEADER_FIELDS,
) -> dict[str, FieldEvidenceResult]:
    """Verify predicted fields against independent PDF/OCR tokens with page & bbox spans."""
    min_ratio = float(load_yaml("configs/evaluation_policy.yaml")["evidence"]["min_phrase_token_ratio"])
    results: dict[str, FieldEvidenceResult] = {}
    for fname in fields:
        raw = pred.get(fname)
        if raw is None or str(raw).strip() == "":
            results[fname] = FieldEvidenceResult(fname, "missing", False, source_kind, reason="empty_prediction")
            continue
        if not tokens:
            results[fname] = FieldEvidenceResult(
                fname, "unverified", False, "unavailable", reason="no_independent_tokens"
            )
            continue
        pval = normalize_text_nfc(str(raw))
        hits = [t for t in tokens if _match_single_token(fname, pval, t.text)]
        if hits:
            hit = hits[0]
            results[fname] = FieldEvidenceResult(
                fname,
                "verified_spatial",
                True,
                source_kind,
                page=hit.page,
                polygon=hit.polygon,
                token_ids=[h.token_id for h in hits[:3]],
                confidence=hit.confidence,
                reason="token_match" if len(hits) == 1 else "multi_token_match",
            )
            continue
        span = (
            _match_token_span(pval, tokens, min_ratio)
            if fname == "seller_name"
            else (_match_adjacent_id(pval, tokens) if fname in _ID_FIELDS else [])
        )
        if span:
            mean_c = round(sum(t.confidence for t in span) / len(span), 4)
            results[fname] = FieldEvidenceResult(
                fname,
                "verified_spatial",
                True,
                source_kind,
                page=span[0].page,
                polygon=_union_poly(span),
                token_ids=[t.token_id for t in span],
                confidence=mean_c,
                reason="span_match",
            )
            continue
        results[fname] = FieldEvidenceResult(fname, "unverified", False, source_kind, reason="no_matching_token_span")
    return results


def verify_xml_evidence(xml_bytes: bytes, doc_dict: dict[str, Any]) -> dict[str, FieldEvidenceResult]:
    """Independently re-parse XML bytes and confirm every field maps to an actual XPath value."""
    from domain.xml_parser import parse_invoice_xml

    parsed = parse_invoice_xml(xml_bytes, document_id="ev-check")
    out: dict[str, FieldEvidenceResult] = {}
    for fname in VERIFIABLE_HEADER_FIELDS:
        fnode = getattr(parsed, fname, None)
        pval = doc_dict.get(fname)
        if pval is None or str(pval).strip() == "":
            out[fname] = FieldEvidenceResult(fname, "missing", False, "xml_path", reason="empty_prediction")
            continue
        if fnode is not None and fnode.evidence.xml_path and fnode.raw is not None:
            ok = normalize_text_nfc(str(fnode.normalized or fnode.raw)) == normalize_text_nfc(str(pval))
            out[fname] = FieldEvidenceResult(
                fname,
                "verified_xml" if ok else "unverified",
                ok,
                "xml_path",
                xml_path=fnode.evidence.xml_path,
                confidence=1.0 if ok else 0.0,
                reason="xml_path_match" if ok else "xml_value_mismatch",
            )
        else:
            out[fname] = FieldEvidenceResult(fname, "unverified", False, "xml_path", reason="missing_xml_path")
    return out


def summarize_evidence(ev_map: dict[str, FieldEvidenceResult], critical_only: bool = False) -> dict[str, Any]:
    """Compute evidence match ratio, spatial coverage, and unsupported counts."""
    keys = CRITICAL_FIELDS if critical_only else tuple(ev_map.keys())
    checked = [ev_map[k] for k in keys if k in ev_map and ev_map[k].status != "missing"]
    supported = sum(1 for r in checked if r.supported)
    spatial = sum(1 for r in checked if r.status == "verified_spatial" and r.polygon is not None)
    xml_ok = sum(1 for r in checked if r.status == "verified_xml" and r.xml_path is not None)
    unsupported = sum(1 for r in checked if not r.supported)
    return {
        "checked": len(checked),
        "supported": supported,
        "unsupported": unsupported,
        "verified_spatial": spatial,
        "verified_xml": xml_ok,
        "evidence_accuracy": round(supported / len(checked), 4) if checked else None,
        "spatial_or_xml_ratio": round((spatial + xml_ok) / len(checked), 4) if checked else None,
    }
