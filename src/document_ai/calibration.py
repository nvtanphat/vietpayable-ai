"""Measured reliability scoring, calibration metrics, and full-invoice auto-ready policy."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from domain.config import load_yaml


@dataclass(frozen=True)
class ReliabilitySignals:
    ocr_confidence: float | None
    evidence_match_ratio: float | None
    schema_completeness: float
    arithmetic_valid: bool
    schema_valid: bool
    line_items_valid: bool
    all_critical_present: bool
    duplicate_detected: bool
    po_match_ok: bool
    supported_xml_or_trusted_pdf: bool
    has_blocking_exception: bool
    unsupported_critical_count: int
    cross_source_agreement: float | None = None
    doc_quality_score: float | None = None


@dataclass(frozen=True)
class AbstentionDecision:
    reliability_score: float
    reliability_kind: str  # "heuristic" | "temperature_calibrated"
    calibrated_prob_correct: float | None
    auto_ready: bool
    extraction_ok: bool
    validation_ok: bool
    veto_reasons: list[str] = field(default_factory=list)


def compute_brier_and_ece(probs: list[float], labels: list[int], bins: int = 10) -> dict[str, float]:
    """Compute Brier score and Expected Calibration Error with explicit bin count."""
    if not probs or len(probs) != len(labels):
        raise ValueError("probs and labels must be non-empty and equal length")
    n = len(probs)
    brier = sum((p - y) ** 2 for p, y in zip(probs, labels, strict=True)) / n
    ece = 0.0
    for bi in range(bins):
        lo, hi = bi / bins, (bi + 1) / bins
        bucket = [(p, y) for p, y in zip(probs, labels, strict=True) if (lo <= p < hi) or (bi == bins - 1 and p == 1.0)]
        if not bucket:
            continue
        avg_p = sum(p for p, _ in bucket) / len(bucket)
        avg_y = sum(y for _, y in bucket) / len(bucket)
        ece += (len(bucket) / n) * abs(avg_p - avg_y)
    return {"brier": round(brier, 6), "ece": round(ece, 6), "bins": float(bins), "n": float(n)}


def evaluate_abstention(signals: ReliabilitySignals, temperature: float | None = None) -> AbstentionDecision:
    """Separate heuristic reliability score from calibrated probability and enforce safe auto-ready."""
    cfg = load_yaml("configs/evaluation_policy.yaml")["auto_ready"]
    threshold = float(cfg.get("reliability_threshold_heuristic", 0.90))
    use_temp = temperature if temperature is not None else None
    vetoes: list[str] = []

    if not signals.schema_valid:
        vetoes.append("INVALID_SCHEMA")
    if cfg.get("require_all_critical_fields", True) and not signals.all_critical_present:
        vetoes.append("MISSING_CRITICAL_FIELD")
    if not signals.arithmetic_valid:
        vetoes.append("ARITHMETIC_MISMATCH")
    if cfg.get("require_valid_line_items", True) and not signals.line_items_valid:
        vetoes.append("INVALID_LINE_ITEMS")
    if cfg.get("require_no_duplicate", True) and signals.duplicate_detected:
        vetoes.append("DUPLICATE_INVOICE")
    if signals.unsupported_critical_count > 0:
        vetoes.append("UNSUPPORTED_CRITICAL_VALUE")
    if signals.has_blocking_exception:
        vetoes.append("BLOCKING_EXCEPTION")
    if cfg.get("require_independent_evidence", True) and (
        signals.evidence_match_ratio is None or signals.evidence_match_ratio < 1.0
    ):
        vetoes.append("EVIDENCE_UNVERIFIED")
    if cfg.get("require_po_match_for_posting", True) and not signals.po_match_ok:
        vetoes.append("PO_MATCH_REQUIRED")
    if cfg.get("vlm_requires_human_review_by_default", True) and not signals.supported_xml_or_trusted_pdf:
        vetoes.append("HUMAN_REVIEW_VLM_ROUTE")

    # Weighted average of actually observed signals only (never inject fake constants).
    weighted_terms: list[tuple[float, float]] = [
        (0.25, signals.schema_completeness),
        (0.20, 1.0 if signals.arithmetic_valid else 0.0),
    ]
    if signals.ocr_confidence is not None:
        weighted_terms.append((0.20, max(0.0, min(1.0, signals.ocr_confidence))))
    if signals.evidence_match_ratio is not None:
        weighted_terms.append((0.25, max(0.0, min(1.0, signals.evidence_match_ratio))))
    if signals.cross_source_agreement is not None:
        weighted_terms.append((0.10, max(0.0, min(1.0, signals.cross_source_agreement))))
    if signals.doc_quality_score is not None:
        weighted_terms.append((0.10, max(0.0, min(1.0, signals.doc_quality_score))))
    w_sum = sum(w for w, _ in weighted_terms)
    score = round(sum(w * v for w, v in weighted_terms) / max(1e-6, w_sum), 4)
    if score < threshold:
        vetoes.append("LOW_RELIABILITY_SCORE")

    cal_prob: float | None = None
    kind = "heuristic"
    if use_temp is not None and use_temp > 0:
        clamped = max(1e-4, min(1.0 - 1e-4, score))
        logit = math.log(clamped / (1.0 - clamped)) / max(0.1, use_temp)
        cal_prob = round(1.0 / (1.0 + math.exp(-logit)), 4)
        kind = "temperature_calibrated"

    extraction_ok = signals.schema_valid and signals.all_critical_present and signals.unsupported_critical_count == 0
    validation_ok = (
        extraction_ok and signals.arithmetic_valid and signals.line_items_valid and not signals.duplicate_detected
    )
    return AbstentionDecision(
        reliability_score=score,
        reliability_kind=kind,
        calibrated_prob_correct=cal_prob,
        auto_ready=len(vetoes) == 0,
        extraction_ok=extraction_ok,
        validation_ok=validation_ok,
        veto_reasons=sorted(set(vetoes)),
    )


def fit_temperature_on_dev(scores: list[float], labels: list[int]) -> float:
    """Fit single scalar temperature T on dev split by grid NLL minimization (never on test)."""
    if not scores or len(scores) != len(labels):
        return 1.0
    best_t, best_nll = 1.0, float("inf")
    for step in range(5, 51):
        t = step / 10.0
        nll = 0.0
        for s, y in zip(scores, labels, strict=True):
            c = max(1e-4, min(1.0 - 1e-4, s))
            p = 1.0 / (1.0 + math.exp(-(math.log(c / (1.0 - c)) / t)))
            p = max(1e-6, min(1.0 - 1e-6, p))
            nll -= y * math.log(p) + (1 - y) * math.log(1.0 - p)
        if nll < best_nll:
            best_nll, best_t = nll, t
    return best_t
