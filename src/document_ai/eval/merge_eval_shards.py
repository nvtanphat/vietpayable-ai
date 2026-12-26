"""Merge sharded evaluation JSONL outputs and emit JSON, CSV, and SHA-256 verification."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from document_ai.eval.detailed_report import build_detailed_eval_report
from document_ai.eval.full_eval_runner import _pstats


def _load_dedup(files: list[Path]) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for rf in files:
        for line in rf.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            by_id[str(rec["document_id"])] = rec
    return [by_id[k] for k in sorted(by_id)]


def _write_csv_summary(records: list[dict[str, Any]], csv_path: Path) -> None:
    cols = [
        "document_id", "channel", "stratum", "layout_family", "test_cohort", "page_count",
        "schema_valid", "truncated", "ocr_source", "ocr_mean_confidence", "reliability_score",
        "auto_ready", "latency_ms", "load_ms", "preprocess_ms", "ocr_ms", "vlm_ms", "evidence_ms",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in records:
            sm = r.get("stage_ms") or {}
            w.writerow({
                "document_id": r["document_id"], "channel": r.get("channel"), "stratum": r.get("stratum"),
                "layout_family": r.get("layout_family"), "test_cohort": r.get("test_cohort"),
                "page_count": r.get("page_count"), "schema_valid": r.get("schema_valid"),
                "truncated": r.get("truncated"), "ocr_source": r.get("ocr_source"),
                "ocr_mean_confidence": r.get("ocr_mean_confidence"),
                "reliability_score": r.get("reliability_score"), "auto_ready": r.get("auto_ready"),
                "latency_ms": r.get("latency_ms"), "load_ms": sm.get("load"),
                "preprocess_ms": sm.get("preprocess"), "ocr_ms": sm.get("ocr"),
                "vlm_ms": sm.get("vlm"), "evidence_ms": sm.get("evidence"),
            })


def merge_eval_jsonl_files(
    record_files: list[Path],
    out_json: Path,
    label: str,
    hybrid_files: list[Path] | None = None,
) -> dict[str, Any]:
    """Recompute all metrics directly from saved per-document JSONL predictions."""
    vlm_recs = _load_dedup(record_files)
    lats = [float(r["latency_ms"]) for r in vlm_recs]
    by_ch: dict[str, list[float]] = {}
    by_cx: dict[str, list[float]] = {}
    stages: dict[str, list[float]] = {}
    for r in vlm_recs:
        by_ch.setdefault(str(r["channel"]), []).append(float(r["latency_ms"]))
        lc = len(r["gold"].get("line_items", []))
        cx = "lines_1_6" if lc <= 6 else ("lines_7_20" if lc <= 20 else "lines_21_plus")
        by_cx.setdefault(cx, []).append(float(r["latency_ms"]))
        for k, v in (r.get("stage_ms") or {}).items():
            stages.setdefault(k, []).append(float(v))

    report: dict[str, Any] = {
        "gate": f"MERGED-{label.upper()}",
        "documents": len(vlm_recs),
        "vlm_only": build_detailed_eval_report(vlm_recs),
        "vlm_latency_ms": _pstats(lats),
        "vlm_latency_by_channel_ms": {k: _pstats(v) for k, v in sorted(by_ch.items())},
        "vlm_latency_by_complexity_ms": {k: _pstats(v) for k, v in sorted(by_cx.items())},
        "stage_latency_ms": {k: _pstats(v) for k, v in sorted(stages.items())},
    }
    if hybrid_files:
        hyb_recs = _load_dedup(hybrid_files)
        report["hybrid_pipeline"] = build_detailed_eval_report(hyb_recs)
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    _write_csv_summary(vlm_recs, out_json.with_suffix(".csv"))
    digest = hashlib.sha256(out_json.read_bytes()).hexdigest()
    out_json.with_suffix(".sha256").write_text(f"{digest}  {out_json.name}\n", encoding="utf-8")
    return report
