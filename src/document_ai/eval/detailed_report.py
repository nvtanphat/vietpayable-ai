"""Comprehensive Phase E evaluation metrics: CI, cell-level, taxonomy, and risk-coverage."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Any

from document_ai.calibration import compute_brier_and_ece
from document_ai.metrics import CRITICAL_FIELDS, _norm_field, _norm_num, binomial_upper_bound, evaluate_predictions
from document_ai.multipage_merge import parse_money_tolerant

_CELL_FIELDS = ("sku", "quantity", "unit_price", "line_amount", "vat_rate")


def wilson_ci(hits: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Two-sided Wilson score 95% confidence interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 0.0)
    p = hits / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4))


def _complexity_bucket(line_count: int) -> str:
    if line_count <= 6:
        return "lines_1_6"
    if line_count <= 20:
        return "lines_7_20"
    return "lines_21_plus"


def _cell_accuracy(records: list[dict[str, Any]]) -> dict[str, Any]:
    hits: dict[str, int] = dict.fromkeys(_CELL_FIELDS, 0)
    tot: dict[str, int] = dict.fromkeys(_CELL_FIELDS, 0)
    for rec in records:
        gold_by_id = {str(r.get("row_id", i)): r for i, r in enumerate(rec["gold"].get("line_items", []), 1)}
        pred_by_id = {str(r.get("row_id", i)): r for i, r in enumerate(rec["pred"].get("line_items", []), 1)}
        for rid, g_row in gold_by_id.items():
            p_row = pred_by_id.get(rid)
            for cf in _CELL_FIELDS:
                tot[cf] += 1
                if p_row is None:
                    continue
                if cf == "sku":
                    ok = str(g_row.get(cf, "")).strip().upper() == str(p_row.get(cf, "")).strip().upper()
                elif cf == "vat_rate":
                    gv, pv = parse_money_tolerant(g_row.get(cf)), parse_money_tolerant(p_row.get(cf))
                    if gv is not None and gv > 1:
                        gv /= Decimal("100")
                    if pv is not None and pv > 1:
                        pv /= Decimal("100")
                    ok = gv is not None and pv is not None and abs(gv - pv) < Decimal("0.001")
                else:
                    gv, pv = parse_money_tolerant(g_row.get(cf)), parse_money_tolerant(p_row.get(cf))
                    ok = gv is not None and pv is not None and abs(gv - pv) <= Decimal("1")
                if ok:
                    hits[cf] += 1
    return {cf: round(hits[cf] / max(1, tot[cf]), 4) for cf in _CELL_FIELDS}


def _check_financial_consistency(pred: dict[str, Any]) -> bool:
    sub = parse_money_tolerant(pred.get("subtotal_amount"))
    tax = parse_money_tolerant(pred.get("total_tax_amount"))
    tot = parse_money_tolerant(pred.get("total_amount"))
    if sub is None or tax is None or tot is None:
        return False
    return abs((sub + tax) - tot) <= Decimal("1")


def _classify_doc_errors(rec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if rec.get("truncated"):
        errs.append("output_truncation")
    if not rec.get("schema_valid", True):
        errs.append("schema_serialization_error")
    pred, gold = rec["pred"], rec["gold"]
    ev_ok = rec.get("evidence_supported", {})
    for f in CRITICAL_FIELDS:
        gv = _norm_field(gold.get(f), f)
        pv = _norm_field(pred.get(f), f)
        if not pv and gv:
            errs.append("missing_or_localization_error")
        elif pv and gv and pv != gv:
            if f in ("subtotal_amount", "total_tax_amount", "total_amount"):
                gn, pn = parse_money_tolerant(gold.get(f)), parse_money_tolerant(pred.get(f))
                if gn is not None and pn is not None and gn == pn:
                    errs.append("financial_normalization_error")
                else:
                    errs.append("numeric_perception_or_ocr_error")
            else:
                errs.append("ocr_or_field_localization_error")
        if pv and ev_ok.get(f) is False:
            errs.append("unsupported_or_hallucinated_field")
    g_rows = gold.get("line_items", [])
    p_rows = pred.get("line_items", [])
    if len(g_rows) != len(p_rows):
        errs.append("table_structure_row_count_error")
    elif any(_norm_num(g.get("line_amount")) != _norm_num(p.get("line_amount")) for g, p in zip(g_rows, p_rows, strict=False)):
        errs.append("line_item_association_error")
    if rec.get("page_count", 1) > 1 and not _check_financial_consistency(pred):
        errs.append("cross_page_association_error")
    return sorted(set(errs))


def compute_risk_coverage(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute auto-ready coverage, false-accept rate, and human-review rate."""
    if not records:
        return {"n": 0}
    probs, labels = [], []
    auto_n = auto_err = 0
    for rec in records:
        ev = evaluate_predictions([rec])
        doc_ok = int(ev["all_critical_fields_doc_em"] == 1.0 and ev["unsupported_critical_count"] == 0)
        p = float(rec.get("confidence", 0.0))
        probs.append(max(0.0, min(1.0, p)))
        labels.append(doc_ok)
        if rec.get("auto_ready", False):
            auto_n += 1
            if not doc_ok:
                auto_err += 1
    n = len(records)
    return {
        "n": n,
        "auto_ready_count": auto_n,
        "auto_ready_coverage": round(auto_n / n, 4),
        "human_review_rate": round((n - auto_n) / n, 4),
        "auto_ready_false_accepts": auto_err,
        "auto_ready_upper_95_bound": binomial_upper_bound(auto_err, auto_n, 0.95) if auto_n else 1.0,
        "calibration": compute_brier_and_ece(probs, labels, bins=10),
    }


def build_detailed_eval_report(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Produce complete Phase E evaluation report without altering core metric definitions."""
    overall = evaluate_predictions(records)
    n = len(records)
    doc_hits = int(round(overall["all_critical_fields_doc_em"] * n))
    schema_hits = sum(1 for r in records if r.get("schema_valid", True))
    fin_ok = sum(1 for r in records if _check_financial_consistency(r["pred"]))
    err_counts: Counter[str] = Counter()
    by_channel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_complexity: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_cohort: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_layout: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for rec in records:
        for e in _classify_doc_errors(rec):
            err_counts[e] += 1
        by_channel[str(rec.get("channel", "unknown"))].append(rec)
        by_stratum[str(rec.get("stratum", "unknown"))].append(rec)
        by_complexity[_complexity_bucket(len(rec["gold"].get("line_items", [])))].append(rec)
        by_cohort[str(rec.get("test_cohort", "all"))].append(rec)
        by_layout[str(rec.get("layout_family", "unknown"))].append(rec)

    vlm_img = [r for r in records if r.get("channel") in ("scan", "photo")]
    return {
        "overall": overall,
        "doc_em_wilson_95_ci": list(wilson_ci(doc_hits, n)),
        "schema_validity_rate": round(schema_hits / max(1, n), 4),
        "financial_consistency_rate": round(fin_ok / max(1, n), 4),
        "cell_accuracy": _cell_accuracy(records),
        "error_taxonomy_doc_counts": dict(err_counts.most_common()),
        "by_channel": {k: evaluate_predictions(v) for k, v in sorted(by_channel.items())},
        "by_stratum": {k: evaluate_predictions(v) for k, v in sorted(by_stratum.items())},
        "by_complexity": {k: evaluate_predictions(v) for k, v in sorted(by_complexity.items())},
        "by_test_cohort": {k: evaluate_predictions(v) for k, v in sorted(by_cohort.items())},
        "worst_layouts": sorted(
            [{"layout_family": k, **evaluate_predictions(v)} for k, v in by_layout.items()],
            key=lambda x: (x["all_critical_fields_doc_em"], x["line_item_f1"]),
        )[:6],
        "risk_coverage_all": compute_risk_coverage(records),
        "risk_coverage_scan_photo": compute_risk_coverage(vlm_img),
    }
