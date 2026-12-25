"""Document AI evaluation metrics and exact one-sided binomial upper bounds."""

from __future__ import annotations

import math
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any

from domain.values import normalize_identifier, normalize_text_nfc

CRITICAL_FIELDS = (
    "invoice_number",
    "invoice_date",
    "seller_tax_id",
    "subtotal_amount",
    "total_tax_amount",
    "total_amount",
)
_NUMERIC_FIELDS = {"subtotal_amount", "total_tax_amount", "total_amount"}


def edit_distance(a: str, b: str) -> int:
    """Compute Levenshtein edit distance cleanly for CER/WER."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def compute_cer(pred: str, gold: str) -> float:
    p, g = normalize_text_nfc(pred), normalize_text_nfc(gold)
    if not g:
        return 0.0 if not p else 1.0
    return edit_distance(p, g) / float(len(g))


def _norm_num(value: Any) -> str:
    raw = normalize_text_nfc(str(value)) if value is not None else ""
    if not raw:
        return ""
    try:
        d = Decimal(raw.replace(",", ""))
        return format(d.normalize(), "f") if d != 0 else "0"
    except InvalidOperation:
        return raw


def _norm_field(value: Any, field_name: str) -> str:
    if value is None:
        return ""
    s = normalize_text_nfc(str(value))
    if field_name in _NUMERIC_FIELDS:
        return _norm_num(s)
    if field_name in ("invoice_number", "seller_tax_id", "buyer_tax_id", "po_reference", "sku"):
        return normalize_identifier(s)
    return s


def _row_multiset(rows: list[dict[str, Any]]) -> Counter[tuple[str, str, str]]:
    return Counter(
        (str(r.get("sku", "")).strip().upper(), _norm_num(r.get("quantity")), _norm_num(r.get("line_amount")))
        for r in rows
    )


def evaluate_predictions(
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute critical EM (macro/micro), field F1, multiset line-item F1, and evidence metrics."""
    per_field_hits: dict[str, int] = {f: 0 for f in CRITICAL_FIELDS}
    per_field_tot: dict[str, int] = {f: 0 for f in CRITICAL_FIELDS}
    tp_field = fp_field = fn_field = 0
    tp_row = fp_row = fn_row = 0
    doc_all_critical_hits = 0
    unsupported_critical = 0
    ev_checked = ev_hits = 0

    for rec in records:
        gold = rec["gold"]
        pred = rec["pred"]
        ev_ok = rec.get("evidence_supported", {})
        all_ok = True
        for f in CRITICAL_FIELDS:
            g_val = _norm_field(gold.get(f), f)
            p_val = _norm_field(pred.get(f), f)
            per_field_tot[f] += 1
            if g_val == p_val and g_val != "":
                per_field_hits[f] += 1
                tp_field += 1
            else:
                all_ok = False
                if p_val:
                    fp_field += 1
                if g_val:
                    fn_field += 1
            if f in ev_ok:
                ev_checked += 1
                if ev_ok[f]:
                    ev_hits += 1
            if p_val and ev_ok.get(f) is False:
                unsupported_critical += 1
        if all_ok:
            doc_all_critical_hits += 1

        gold_rows = _row_multiset(list(gold.get("line_items", [])))
        pred_rows = _row_multiset(list(pred.get("line_items", [])))
        matched = sum((gold_rows & pred_rows).values())
        tp_row += matched
        fp_row += sum((pred_rows - gold_rows).values())
        fn_row += sum((gold_rows - pred_rows).values())

    n = max(1, len(records))
    macro_em = sum(per_field_hits[f] / max(1, per_field_tot[f]) for f in CRITICAL_FIELDS) / len(CRITICAL_FIELDS)
    micro_em = sum(per_field_hits.values()) / max(1, sum(per_field_tot.values()))
    field_f1 = (2 * tp_field) / max(1, 2 * tp_field + fp_field + fn_field)
    row_f1 = (2 * tp_row) / max(1, 2 * tp_row + fp_row + fn_row)
    return {
        "documents": len(records),
        "critical_em_macro": round(macro_em, 4),
        "critical_em_micro": round(micro_em, 4),
        "all_critical_fields_doc_em": round(doc_all_critical_hits / n, 4),
        "field_f1": round(field_f1, 4),
        "line_item_f1": round(row_f1, 4),
        "evidence_match_rate": round(ev_hits / ev_checked, 4) if ev_checked else None,
        "unsupported_critical_count": unsupported_critical,
        "per_field_em": {f: round(per_field_hits[f] / max(1, per_field_tot[f]), 4) for f in CRITICAL_FIELDS},
    }


def binomial_upper_bound(errors: int, total: int, confidence: float = 0.95) -> float:
    """Exact one-sided Clopper-Pearson upper confidence bound via bisection."""
    if total <= 0:
        return 1.0
    if errors >= total:
        return 1.0
    alpha = 1.0 - confidence

    def cdf_le(p: float) -> float:
        return sum(
            math.comb(total, k) * (p**k) * ((1.0 - p) ** (total - k))
            for k in range(errors + 1)
        )

    lo, hi = 0.0, 1.0
    for _ in range(64):
        mid = (lo + hi) / 2.0
        if cdf_le(mid) > alpha:
            lo = mid
        else:
            hi = mid
    return round(hi, 6)
