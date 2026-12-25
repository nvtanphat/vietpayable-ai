"""G6 runtime profiling and training-serving parity verification helpers."""

from __future__ import annotations

import hashlib
import statistics
import time
import unicodedata
from collections.abc import Callable
from typing import Any

from domain.values import normalize_text_nfc


def measure_latency_ms(fn: Callable[[], Any], warmup: int = 1, repeats: int = 5) -> dict[str, float]:
    """Measure cold-start and warm latency distribution (P50/P95/mean)."""
    t_cold = time.perf_counter()
    fn()
    cold_ms = (time.perf_counter() - t_cold) * 1000.0
    for _ in range(max(0, warmup - 1)):
        fn()
    samples: list[float] = []
    for _ in range(max(1, repeats)):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    p95_idx = min(len(samples) - 1, int(round(0.95 * (len(samples) - 1))))
    return {
        "cold_ms": round(cold_ms, 2),
        "p50_ms": round(statistics.median(samples), 2),
        "p95_ms": round(samples[p95_idx], 2),
        "mean_ms": round(sum(samples) / len(samples), 2),
        "repeats": float(len(samples)),
    }


def check_parity_digest(
    prompt_text: str,
    max_pixels: int,
    processor_revision: str,
    resize_rule: str = "aspect_preserving_bicubic",
) -> dict[str, Any]:
    """Produce deterministic train/serve parity fingerprint to catch drift."""
    norm_prompt = normalize_text_nfc(prompt_text)
    assert norm_prompt == unicodedata.normalize("NFC", norm_prompt)
    payload = f"{norm_prompt}|{max_pixels}|{processor_revision}|{resize_rule}"
    return {
        "prompt_sha256": hashlib.sha256(norm_prompt.encode("utf-8")).hexdigest(),
        "max_pixels": max_pixels,
        "processor_revision": processor_revision,
        "resize_rule": resize_rule,
        "parity_fingerprint": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    }
