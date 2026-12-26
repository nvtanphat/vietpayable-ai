"""Comprehensive Phase 1/2 evaluation reports: full schema, CI, risk-coverage, and stage timing."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

from document_ai.calibration import compute_brier_and_ece
from document_ai.metrics import CRITICAL_FIELDS, binomial_upper_bound, evaluate_predictions
from document_ai.metrics_schema import fields_equal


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
    return "lines_1_6" if line_count <= 6 else ("lines_7_20" if line_count <= 20 else "lines_21_plus")


def _classify_doc_errors(rec: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if rec.get("truncated"):
        errs.append("output_truncation")
    if not rec.get("schema_valid", True):
        errs.append("schema_serialization_error")
    pred, gold = rec["pred"], rec["gold"]
    ev_ok = rec.get("evidence_supported", {})
    for f in CRITICAL_FIELDS:
        gv, pv = gold.get(f), pred.get(f)
        g_pres = gv is not None and str(gv).strip() != ""
        p_pres = pv is not None and str(pv).strip() != ""
        if g_pres and not p_pres:
            errs.append("missing_or_localization_error")
        elif g_pres and p_pres and not fields_equal(pv, gv, f):
            errs.append("value_mismatch_error")
        if p_pres and ev_ok.get(f) is False:
            errs.append("unsupported_or_hallucinated_field")
    g_rows = list(gold.get("line_items", []))
    p_rows = list(pred.get("line_items", []))
    if len(g_rows) != len(p_rows):
        errs.append("table_structure_row_count_error")
    elif any(not fields_equal(p.get("line_amount"), g.get("line_amount"), "line_amount") for g, p in zip(g_rows, p_rows, strict=False)):
        errs.append("line_item_value_error")
    return sorted(set(errs))


def _doc_is_correct(rec: dict[str, Any]) -> bool:
    """Strict full-schema correctness (all 10 hdr + 7 line cols + evidence + schema)."""
    ev = evaluate_predictions([rec])
    return bool(
        ev["schema_validity_rate"] == 1.0
        and ev["doc_em_full_extracted_schema"] == 1.0
        and ev["unsupported_critical_count"] == 0
    )


def _doc_critical_ok(rec: dict[str, Any]) -> bool:
    ev = evaluate_predictions([rec])
    return bool(
        ev["all_critical_fields_doc_em"] == 1.0
        and ev["unsupported_critical_count"] == 0
        and ev["line_item_f1"] == 1.0
    )


def compute_risk_coverage(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute strict full-schema and critical selective accuracy, FAR, and risk-coverage."""
    if not records:
        return {"n": 0}
    scores: list[float] = []
    labels: list[int] = []
    auto_n = auto_err = crit_err = 0
    for rec in records:
        ok = int(_doc_is_correct(rec))
        c_ok = int(_doc_critical_ok(rec))
        s = float(rec.get("reliability_score", rec.get("confidence", 0.0)))
        scores.append(max(0.0, min(1.0, s)))
        labels.append(ok)
        if rec.get("auto_ready", False):
            auto_n += 1
            if not ok:
                auto_err += 1
            if not c_ok:
                crit_err += 1
    n = len(records)
    curve: list[dict[str, Any]] = []
    for thr in (0.5, 0.7, 0.8, 0.85, 0.9, 0.95):
        sel = [y for s, y in zip(scores, labels, strict=True) if s >= thr]
        cov = len(sel) / n
        acc = sum(sel) / len(sel) if sel else None
        far = (len(sel) - sum(sel)) / len(sel) if sel else None
        curve.append({
            "threshold": thr,
            "coverage": round(cov, 4),
            "review_rate": round(1.0 - cov, 4),
            "selective_accuracy": round(acc, 4) if acc is not None else None,
            "false_accept_rate": round(far, 4) if far is not None else None,
            "accepted": len(sel),
        })
    return {
        "n": n,
        "metric_scope": "full_extracted_schema_10hdr_7col_and_evidence",
        "auto_ready_count": auto_n,
        "auto_ready_coverage": round(auto_n / n, 4),
        "human_review_rate": round((n - auto_n) / n, 4),
        "auto_ready_false_accepts": auto_err,
        "auto_ready_critical_false_accepts": crit_err,
        "auto_ready_upper_95_bound": binomial_upper_bound(auto_err, auto_n, 0.95) if auto_n else 1.0,
        "reliability_kind": records[0].get("reliability_kind", "heuristic"),
        "calibration_reference": compute_brier_and_ece(scores, labels, bins=10),
        "risk_coverage_curve": curve,
    }


def _compact(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "documents": ev["documents"],
        "critical_em_macro": ev["critical_em_macro"],
        "all_critical_fields_doc_em": ev["all_critical_fields_doc_em"],
        "full_extracted_header_f1": ev["full_extracted_header"]["f1"],
        "full_canonical_header_f1": ev["full_canonical_header"]["f1"],
        "doc_em_full_extracted_schema": ev["doc_em_full_extracted_schema"],
        "line_item_f1": ev["line_item_f1"],
        "legacy_3col_line_item_f1": ev["legacy_3col_line_item_f1"],
        "numeric_accuracy": ev["numeric_accuracy"],
        "evidence_match_rate": ev["evidence_match_rate"],
        "hallucination_rate": ev["hallucination_rate"],
        "unsupported_critical_count": ev["unsupported_critical_count"],
        "schema_validity_rate": ev["schema_validity_rate"],
    }


def build_detailed_eval_report(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Produce complete leakage-free evaluation report with full-schema and risk-coverage detail."""
    overall = evaluate_predictions(records)
    n = len(records)
    crit_hits = int(round(overall["all_critical_fields_doc_em"] * n))
    err_counts: Counter[str] = Counter()
    by_channel: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_stratum: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_complexity: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_cohort: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_layout: dict[str, list[dict[str, Any]]] = defaultdict(list)
    spatial_checked = spatial_ok = 0

    for rec in records:
        for e in _classify_doc_errors(rec):
            err_counts[e] += 1
        by_channel[str(rec.get("channel", "unknown"))].append(rec)
        by_stratum[str(rec.get("stratum", "unknown"))].append(rec)
        by_complexity[_complexity_bucket(len(rec["gold"].get("line_items", [])))].append(rec)
        by_cohort[str(rec.get("test_cohort", "all"))].append(rec)
        by_layout[str(rec.get("layout_family", "unknown"))].append(rec)
        for ev_d in (rec.get("evidence_detail") or {}).values():
            if ev_d.get("status") != "missing":
                spatial_checked += 1
                if ev_d.get("status") in ("verified_spatial", "verified_xml"):
                    spatial_ok += 1

    vlm_img = [r for r in records if r.get("channel") in ("scan", "photo")]
    fin_ok = 0
    for rec in records:
        from document_ai.multipage_merge import parse_money_tolerant

        sub, tax, tot = (parse_money_tolerant(rec["pred"].get(k)) for k in ("subtotal_amount", "total_tax_amount", "total_amount"))
        if sub is not None and tax is not None and tot is not None and abs((sub + tax) - tot) <= 1:
            fin_ok += 1
    return {
        "overall": overall,
        "schema_validity_rate": overall["schema_validity_rate"],
        "financial_consistency_rate": round(fin_ok / max(1, n), 4),
        "cell_accuracy": overall["line_item_extracted_detail"]["cell_accuracy"],
        "doc_em_wilson_95_ci": list(wilson_ci(crit_hits, n)),
        "evidence_spatial_or_xml_coverage": round(spatial_ok / spatial_checked, 4) if spatial_checked else None,
        "error_taxonomy_doc_counts": dict(err_counts.most_common()),
        "by_channel": {k: _compact(evaluate_predictions(v)) for k, v in sorted(by_channel.items())},
        "by_stratum": {k: _compact(evaluate_predictions(v)) for k, v in sorted(by_stratum.items())},
        "by_complexity": {k: _compact(evaluate_predictions(v)) for k, v in sorted(by_complexity.items())},
        "by_test_cohort": {k: _compact(evaluate_predictions(v)) for k, v in sorted(by_cohort.items())},
        "worst_layouts": sorted(
            [{"layout_family": k, **_compact(evaluate_predictions(v))} for k, v in by_layout.items()],
            key=lambda x: (x["doc_em_full_extracted_schema"], x["line_item_f1"]),
        )[:8],
        "risk_coverage_all": compute_risk_coverage(records),
        "risk_coverage_scan_photo": compute_risk_coverage(vlm_img),
    }
