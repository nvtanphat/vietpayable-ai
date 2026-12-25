"""Confidence calibration, reliability metrics, and hard-rule abstention gate."""

from __future__ import annotations

import math
from dataclasses import dataclass

from domain.config import load_yaml


@dataclass(frozen=True)
class ReliabilitySignals:
    ocr_confidence: float
    evidence_match_ratio: float
    arithmetic_valid: bool
    schema_valid: bool
    supported_xml_or_trusted_pdf: bool
    has_blocking_exception: bool
    unsupported_critical_count: int


@dataclass(frozen=True)
class AbstentionDecision:
    calibrated_prob_correct: float
    auto_ready: bool
    veto_reasons: list[str]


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
    """Combine calibrated risk score with mandatory hard safety veto rules."""
    cfg = load_yaml("configs/calibration_policy.yaml")["calibration"]
    threshold = float(cfg["default_doc_abstention_threshold"])
    temp = float(cfg.get("temperature", 1.0) if temperature is None else temperature)
    vetoes: list[str] = []
    if not signals.schema_valid:
        vetoes.append("INVALID_SCHEMA")
    if not signals.arithmetic_valid:
        vetoes.append("ARITHMETIC_MISMATCH")
    if signals.unsupported_critical_count > 0:
        vetoes.append("UNSUPPORTED_CRITICAL_VALUE")
    if signals.has_blocking_exception:
        vetoes.append("BLOCKING_EXCEPTION")
    if signals.evidence_match_ratio < 1.0:
        vetoes.append("EVIDENCE_MISSING")

    raw_score = max(1e-4, min(1.0 - 1e-4, 0.55 * signals.ocr_confidence + 0.45 * signals.evidence_match_ratio))
    logit = math.log(raw_score / (1.0 - raw_score))
    scaled = logit / max(0.1, temp)
    prob = 1.0 / (1.0 + math.exp(-scaled))
    if prob < threshold:
        vetoes.append("LOW_CONFIDENCE")

    return AbstentionDecision(
        calibrated_prob_correct=round(prob, 4),
        auto_ready=len(vetoes) == 0,
        veto_reasons=vetoes,
    )
