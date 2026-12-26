"""Full-schema Document AI evaluation metrics, line-item column checks, and exact bounds."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

from document_ai.metrics_schema import (
    CRITICAL_FIELDS,
    EXTRACTED_HEADER_FIELDS,
    FULL_SCHEMA_HEADER_FIELDS,
    LINE_ITEM_EXTRACTED_COLS,
    LINE_ITEM_FULL_COLS,
    fields_equal,
    norm_field,
    norm_num,
    row_signature,
)
from domain.values import normalize_text_nfc

_norm_field = norm_field
_norm_num = norm_num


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
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = curr
    return prev[-1]


def compute_cer(pred: str, gold: str) -> float:
    p, g = normalize_text_nfc(pred), normalize_text_nfc(gold)
    return (0.0 if not p else 1.0) if not g else edit_distance(p, g) / float(len(g))


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    prec = tp / max(1, tp + fp) if (tp + fp) else 0.0
    rec = tp / max(1, tp + fn) if (tp + fn) else 0.0
    f1 = (2 * tp) / max(1, 2 * tp + fp + fn) if (tp + fp + fn) else 0.0
    return round(prec, 4), round(rec, 4), round(f1, 4)


def _eval_header_group(records: list[dict[str, Any]], fields: tuple[str, ...]) -> dict[str, Any]:
    hits = dict.fromkeys(fields, 0)
    tots = dict.fromkeys(fields, 0)
    tp = fp = fn = doc_all = missing_gt = missing_pred = 0
    for rec in records:
        gold, pred = rec["gold"], rec["pred"]
        all_ok = True
        for f in fields:
            gv, pv = gold.get(f), pred.get(f)
            g_pres = gv is not None and str(gv).strip() != ""
            p_pres = pv is not None and str(pv).strip() != ""
            if not g_pres and not p_pres:
                continue
            tots[f] += 1
            if not g_pres:
                missing_gt += 1
            if g_pres and not p_pres:
                missing_pred += 1
            if g_pres and p_pres and fields_equal(pv, gv, f):
                hits[f] += 1
                tp += 1
            else:
                all_ok = False
                if p_pres:
                    fp += 1
                if g_pres:
                    fn += 1
        doc_all += int(all_ok)
    prec, rec_v, f1 = _prf(tp, fp, fn)
    macro = sum(hits[f] / max(1, tots[f]) for f in fields if tots[f] > 0) / max(
        1, sum(1 for f in fields if tots[f] > 0)
    )
    micro = tp / max(1, sum(tots.values()))
    return {
        "em_macro": round(macro, 4),
        "em_micro": round(micro, 4),
        "doc_em": round(doc_all / max(1, len(records)), 4),
        "precision": prec,
        "recall": rec_v,
        "f1": f1,
        "missing_rate": round(missing_pred / max(1, sum(tots.values()) - missing_gt), 4),
        "per_field_em": {f: round(hits[f] / max(1, tots[f]), 4) if tots[f] else None for f in fields},
    }


def _eval_line_items(records: list[dict[str, Any]], cols: tuple[str, ...]) -> dict[str, Any]:
    tp = fp = fn = missing_rows = extra_rows = dup_rows = 0
    cell_hits = dict.fromkeys(cols, 0)
    cell_tot = dict.fromkeys(cols, 0)
    num_hits = num_tot = 0
    numeric_cols = {
        "quantity",
        "unit_price",
        "discount_rate",
        "discount_amount",
        "line_amount",
        "vat_rate",
        "vat_amount",
    }

    for rec in records:
        g_rows = list(rec["gold"].get("line_items", []))
        p_rows = list(rec["pred"].get("line_items", []))
        g_cnt = Counter(row_signature(r, cols) for r in g_rows)
        p_cnt = Counter(row_signature(r, cols) for r in p_rows)
        tp += sum((g_cnt & p_cnt).values())
        fp += sum((p_cnt - g_cnt).values())
        fn += sum((g_cnt - p_cnt).values())
        if len(p_rows) < len(g_rows):
            missing_rows += len(g_rows) - len(p_rows)
        elif len(p_rows) > len(g_rows):
            extra_rows += len(p_rows) - len(g_rows)
        # Count extra repeated rows beyond legitimate gold multiplicity on core extracted columns
        # so absent full-only columns (e.g. discount_amount) are not misreported as duplicates.
        g_dup_cnt = Counter(row_signature(r, LINE_ITEM_EXTRACTED_COLS) for r in g_rows)
        p_dup_cnt = Counter(row_signature(r, LINE_ITEM_EXTRACTED_COLS) for r in p_rows)
        dup_rows += sum(max(0, c - g_dup_cnt.get(sig, 0)) for sig, c in p_dup_cnt.items() if c > 1)

        g_by_id = {str(r.get("row_id", i)): r for i, r in enumerate(g_rows, 1)}
        p_by_id = {str(r.get("row_id", i)): r for i, r in enumerate(p_rows, 1)}
        for rid, gr in g_by_id.items():
            pr = p_by_id.get(rid)
            for c in cols:
                cell_tot[c] += 1
                is_num = c in numeric_cols
                if is_num:
                    num_tot += 1
                if pr is not None and fields_equal(pr.get(c), gr.get(c), c):
                    cell_hits[c] += 1
                    if is_num:
                        num_hits += 1
    prec, rec_v, f1 = _prf(tp, fp, fn)
    return {
        "precision": prec,
        "recall": rec_v,
        "f1": f1,
        "complete_row_accuracy": round(tp / max(1, tp + fn), 4),
        "missing_rows": missing_rows,
        "extra_rows": extra_rows,
        "duplicate_rows": dup_rows,
        "numeric_accuracy": round(num_hits / max(1, num_tot), 4),
        "cell_accuracy": {c: round(cell_hits[c] / max(1, cell_tot[c]), 4) for c in cols},
    }


def evaluate_predictions(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute critical, full-extracted, full-canonical, line-item, evidence, and hallucination metrics."""
    crit = _eval_header_group(records, CRITICAL_FIELDS)
    ext_hdr = _eval_header_group(records, EXTRACTED_HEADER_FIELDS)
    full_hdr = _eval_header_group(records, FULL_SCHEMA_HEADER_FIELDS)
    li_ext = _eval_line_items(records, LINE_ITEM_EXTRACTED_COLS)
    li_full = _eval_line_items(records, LINE_ITEM_FULL_COLS)
    li_legacy = _eval_line_items(records, ("sku", "quantity", "line_amount"))

    ev_checked = ev_hits = unsupported_crit = hallucinated = pred_non_empty = schema_hits = doc_full_ok = 0
    for rec in records:
        schema_hits += int(bool(rec.get("schema_valid", True)))
        ev_ok = rec.get("evidence_supported", {})
        pred, gold = rec["pred"], rec["gold"]
        for f in EXTRACTED_HEADER_FIELDS:
            pv = pred.get(f)
            if pv is not None and str(pv).strip() != "":
                pred_non_empty += 1
                if ev_ok.get(f) is False:
                    hallucinated += 1
            if f in CRITICAL_FIELDS:
                if f in ev_ok:
                    ev_checked += 1
                    ev_hits += int(bool(ev_ok[f]))
                if pv is not None and str(pv).strip() != "" and ev_ok.get(f) is False:
                    unsupported_crit += 1
        hdr_ok = all(
            fields_equal(pred.get(f), gold.get(f), f)
            for f in EXTRACTED_HEADER_FIELDS
            if gold.get(f) is not None and str(gold.get(f)).strip() != ""
        )
        g_rows = Counter(row_signature(r, LINE_ITEM_EXTRACTED_COLS) for r in gold.get("line_items", []))
        p_rows = Counter(row_signature(r, LINE_ITEM_EXTRACTED_COLS) for r in pred.get("line_items", []))
        if hdr_ok and g_rows == p_rows:
            doc_full_ok += 1

    n = max(1, len(records))
    return {
        "documents": len(records),
        "critical_em_macro": crit["em_macro"],
        "critical_em_micro": crit["em_micro"],
        "all_critical_fields_doc_em": crit["doc_em"],
        "field_f1": ext_hdr["f1"],
        "critical_field_f1": crit["f1"],
        "full_extracted_header": ext_hdr,
        "full_canonical_header": full_hdr,
        "doc_em_full_extracted_schema": round(doc_full_ok / n, 4),
        "line_item_precision": li_ext["precision"],
        "line_item_recall": li_ext["recall"],
        "line_item_f1": li_ext["f1"],
        "line_item_extracted_detail": li_ext,
        "line_item_full_canonical_detail": li_full,
        "legacy_3col_line_item_f1": li_legacy["f1"],
        "numeric_accuracy": li_ext["numeric_accuracy"],
        "schema_validity_rate": round(schema_hits / n, 4),
        "missing_field_rate": ext_hdr["missing_rate"],
        "evidence_match_rate": round(ev_hits / ev_checked, 4) if ev_checked else None,
        "evidence_checked_count": ev_checked,
        "unsupported_critical_count": unsupported_crit,
        "hallucination_rate": round(hallucinated / max(1, pred_non_empty), 4) if ev_checked else None,
        "per_field_em": crit["per_field_em"],
    }


def binomial_upper_bound(errors: int, total: int, confidence: float = 0.95) -> float:
    """Exact one-sided Clopper-Pearson upper confidence bound via bisection."""
    if total <= 0 or errors >= total:
        return 1.0
    alpha = 1.0 - confidence

    def cdf_le(p: float) -> float:
        return sum(math.comb(total, k) * (p**k) * ((1.0 - p) ** (total - k)) for k in range(errors + 1))

    lo, hi = 0.0, 1.0
    for _ in range(64):
        mid = (lo + hi) / 2.0
        if cdf_le(mid) > alpha:
            lo = mid
        else:
            hi = mid
    return round(hi, 6)
