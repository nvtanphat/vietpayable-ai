"""Shared Phase 2 error-taxonomy breakdown and independent evidence alignment helpers."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from document_ai.metrics import CRITICAL_FIELDS, evaluate_predictions
from domain.values import normalize_text_nfc, strip_diacritics


def normalize_digits_compact(text: str) -> str:
    """Strip spaces and numeric separators for conservative evidence presence checks."""
    return normalize_text_nfc(text).replace(" ", "").replace(".", "").replace(",", "")


def evidence_support_from_text(pred: dict[str, Any], source_text: str) -> dict[str, bool]:
    """Check whether each predicted critical field appears verbatim in independent source text."""
    norm_src = normalize_text_nfc(source_text)
    compact_src = normalize_digits_compact(source_text)
    support: dict[str, bool] = {}
    for field_name in CRITICAL_FIELDS:
        raw = pred.get(field_name)
        if raw is None or str(raw).strip() == "":
            continue
        val = normalize_text_nfc(str(raw))
        if field_name in ("subtotal_amount", "total_tax_amount", "total_amount"):
            support[field_name] = normalize_digits_compact(val) in compact_src
        else:
            support[field_name] = val in norm_src or normalize_digits_compact(val) in compact_src
    return support


def summarize_with_taxonomy(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute overall metrics plus breakdowns by channel, stratum, and test/dev cohort."""
    by_channel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_channel[str(rec.get("channel", "unknown"))].append(rec)
        by_stratum[str(rec.get("stratum", "unknown"))].append(rec)

    return {
        "overall": evaluate_predictions(records),
        "by_channel": {k: evaluate_predictions(v) for k, v in sorted(by_channel.items())},
        "by_stratum": {k: evaluate_predictions(v) for k, v in sorted(by_stratum.items())},
    }


def parse_kv_from_ocr_text(text: str) -> dict[str, Any]:
    """Extract canonical invoice JSON schema from raw OCR/VL text using diacritic-folded anchors."""
    import re

    norm = strip_diacritics(normalize_text_nfc(text)).lower()
    patterns = {
        "invoice_number": r"\b(?:so|s6)\s*:\s*([a-z0-9-]+)",
        "invoice_series": r"ky\s*hieu\s*:\s*([a-z0-9-]+)",
        "invoice_date": r"ngay\s*:\s*(\d{4}-\d{2}-\d{2})",
        "seller_tax_id": r"don\s*vi\s*ban(?:\s+hang)?\s*:.+?mst(?:\s+ban)?\s*:\s*([0-9-]+)",
        "subtotal_amount": r"cong\s*tien\s*hang(?:\s*\(chua\s*thue\))?\s*:\s*([0-9.,]+)",
        "total_tax_amount": r"(?:tong\s+)?tien\s*thue\s*gtgt\s*:\s*([0-9.,]+)",
        "total_amount": r"tong(?:\s+cong)?(?:\s+tien)?\s+thanh\s*toan\s*:\s*([0-9.,]+)",
    }
    out: dict[str, Any] = {"line_items": []}
    for key, pat in patterns.items():
        m = re.search(pat, norm)
        if m:
            val = m.group(1).strip()
            if key in ("invoice_series",):
                val = val.upper()
            if key in ("subtotal_amount", "total_tax_amount", "total_amount"):
                val = val.replace(".", "").replace(",", "")
            out[key] = val
    return out
