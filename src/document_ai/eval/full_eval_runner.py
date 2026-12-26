"""Leakage-free shardable evaluation runner supporting pretrained, finetuned, and hybrid modes."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from document_ai.eval.benchmark_helpers import gold_view_from_canonical, load_split_rows
from document_ai.eval.detailed_report import build_detailed_eval_report
from document_ai.eval.eval_helpers import (
    build_reliability_decision,
    check_pred_arithmetic,
    compute_doc_quality_score,
    eval_hybrid_digital_pdf,
    extract_independent_tokens,
)
from document_ai.evidence_audit import verify_pred_against_tokens
from document_ai.page_pipeline import PageExtractionConfig, extract_document_page_aware
from document_ai.preprocessing import adaptive_preprocess
from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
from domain.config import load_yaml


def _pstats(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"n": 0.0, "p50": 0.0, "p95": 0.0}
    sv = sorted(vals)
    m = len(sv)
    return {"n": float(m), "p50": round(sv[m // 2], 1), "p95": round(sv[min(m - 1, int(m * 0.95))], 1)}


def _stratified_shard(rows: list[dict[str, Any]], shard_idx: int, shard_total: int) -> list[dict[str, Any]]:
    by_s: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda x: str(x["document_id"])):
        by_s.setdefault(str(r.get("stratum", "")), []).append(r)
    ordered: list[dict[str, Any]] = []
    for sk in sorted(by_s):
        ordered.extend(by_s[sk])
    return [r for i, r in enumerate(ordered) if i % shard_total == shard_idx]


def _load_and_prep_pages(dd: Path, row: dict[str, Any], use_deskew: bool) -> tuple[list[Any], float, float]:
    import cv2
    import numpy as np
    from PIL import Image

    t_load = time.perf_counter()
    raw_imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"]]
    load_ms = (time.perf_counter() - t_load) * 1000.0
    t_prep = time.perf_counter()
    if use_deskew and row["channel"] in ("scan", "photo"):
        out = []
        for im in raw_imgs:
            bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
            out.append(Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr, allow_clahe=False).image_bgr, cv2.COLOR_BGR2RGB)))
        raw_imgs = out
    return raw_imgs, round(load_ms, 2), round((time.perf_counter() - t_prep) * 1000.0, 2)


def run_eval_shard(
    data_root: Path,
    out_dir: Path,
    split_name: str,
    shard_idx: int,
    shard_total: int,
    adapter_dir: str | None,
    mode_label: str = "finetuned",
    use_deskew: bool = True,
    max_pixels: int = 1_048_576,
    proactive_bands: int = 2,
    photo_max_pixels: int = 1_572_864,
) -> dict[str, Any]:
    """Run one shard with ZERO GT leakage, real independent OCR/PDF evidence, and stage timing."""
    import torch

    t0 = time.perf_counter()
    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(str(c["repo_id"]) for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    use_adapter = adapter_dir if mode_label != "pretrained" else None
    adapter_sha = hashlib.sha256((Path(use_adapter) / "adapter_model.safetensors").read_bytes()).hexdigest() if use_adapter else None
    rows = load_split_rows(data_root, split_name)
    shard_rows = _stratified_shard(rows, shard_idx, shard_total)
    ocr_cache = Path("/tmp/vp_ocr_cache")
    print(f"EVAL mode={mode_label} split={split_name} shard={shard_idx}/{shard_total} docs={len(shard_rows)} adapter={adapter_sha}", flush=True)

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    model, processor, load_meta = load_qwen_vl(
        repo_id, max_pixels=max(max_pixels, photo_max_pixels),
        adapter_path=use_adapter, load_in_4bit=False, merge_adapter=bool(use_adapter),
    )
    Path(f"/tmp/vp_eval_loaded_{mode_label}_{split_name}_{shard_idx}of{shard_total}.flag").write_text("ok", encoding="utf-8")

    def infer_fn(imgs: list[Any], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    vlm_recs, hyb_recs = [], []
    stage_ms: dict[str, list[float]] = {"load": [], "preprocess": [], "ocr": [], "vlm": [], "evidence": []}
    for idx, row in enumerate(shard_rows, start=1):
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        gold = gold_view_from_canonical(canon)
        imgs, load_ms, prep_ms = _load_and_prep_pages(dd, row, use_deskew)
        doc_q = compute_doc_quality_score(imgs)
        ind_toks, ocr_conf, src_kind, ocr_ms = extract_independent_tokens(dd, row, imgs, ocr_cache_dir=ocr_cache)

        doc_pix = photo_max_pixels if row["channel"] in ("scan", "photo") else max_pixels
        cfg = PageExtractionConfig(max_pixels=doc_pix, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2, segment_prompt=EXTRACTION_PROMPT)
        out = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=proactive_bands)
        vlm_ms = float(out["latency_ms"])

        t_ev = time.perf_counter()
        ev_map = verify_pred_against_tokens(out["parsed"], ind_toks, src_kind)
        ev_ms = round((time.perf_counter() - t_ev) * 1000.0, 2)
        math_ok, lines_ok = check_pred_arithmetic(out["parsed"])
        rel = build_reliability_decision(out["parsed"], ev_map, bool(out["schema_valid"]), ocr_conf, doc_q, trusted_det=False, po_match_ok=False, arith_valid=math_ok, line_items_valid=lines_ok)
        trunc = any(bool(c.get("truncated")) for c in out.get("calls", []))
        stage_ms["load"].append(load_ms)
        stage_ms["preprocess"].append(prep_ms)
        stage_ms["ocr"].append(ocr_ms)
        stage_ms["vlm"].append(vlm_ms)
        stage_ms["evidence"].append(ev_ms)

        base_rec: dict[str, Any] = {
            "document_id": row["document_id"], "channel": row["channel"], "stratum": row["stratum"],
            "layout_family": row.get("layout_family", "unknown"), "test_cohort": row.get("test_cohort", "all"),
            "page_count": len(row["pages"]), "mode": mode_label, "gold": gold, "pred": out["parsed"],
            "schema_valid": bool(out["schema_valid"]), "truncated": trunc,
            "evidence_supported": {k: v.supported for k, v in ev_map.items()},
            "evidence_detail": {k: v.to_dict() for k, v in ev_map.items()},
            "ocr_source": src_kind, "ocr_mean_confidence": ocr_conf, "doc_quality_score": doc_q,
            "latency_ms": vlm_ms, "stage_ms": {"load": load_ms, "preprocess": prep_ms, "ocr": ocr_ms, "vlm": vlm_ms, "evidence": ev_ms},
            "calls": out.get("calls", []),
            **rel,
        }
        vlm_recs.append(base_rec)

        if mode_label != "pretrained":
            hyb_pdf = eval_hybrid_digital_pdf(dd, row)
            if hyb_pdf is not None:
                h_pred, h_ev_map, h_math, h_lines, h_ms = hyb_pdf
                h_rel = build_reliability_decision(h_pred, h_ev_map, True, 1.0, doc_q, trusted_det=True, po_match_ok=True, arith_valid=h_math, line_items_valid=h_lines)
                hyb_recs.append({
                    **base_rec, "pred": h_pred, "route": "digital_pdf", "latency_ms": h_ms,
                    "evidence_supported": {k: v.supported for k, v in h_ev_map.items()},
                    "evidence_detail": {k: v.to_dict() for k, v in h_ev_map.items()},
                    "ocr_source": "pdf_text", **h_rel,
                })
            else:
                hyb_recs.append({**base_rec, "route": f"vlm_{row['channel']}"})
        if idx % 10 == 0 or idx == len(shard_rows):
            print(f"[EVAL {mode_label} S{shard_idx} {idx}/{len(shard_rows)}] elapsed={time.perf_counter()-t0:.1f}s vlm={vlm_ms:.0f}ms ocr={ocr_ms:.0f}ms", flush=True)

    prefix = f"eval_{mode_label}_{split_name}_{shard_idx}of{shard_total}"
    out_p = out_dir / f"{prefix}.json"
    recs_p = out_dir / f"{prefix}_records.jsonl"
    recs_p.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in vlm_recs) + "\n", encoding="utf-8")
    report: dict[str, Any] = {
        "gate": f"EVAL-{mode_label.upper()}-{split_name.upper()}-{shard_idx}OF{shard_total}",
        "mode": mode_label, "split": split_name, "shard_idx": shard_idx, "shard_total": shard_total,
        "load_meta": load_meta, "adapter_sha256": adapter_sha,
        "use_deskew": use_deskew, "max_pixels": max_pixels, "photo_max_pixels": photo_max_pixels, "mp_bands": proactive_bands,
        "vlm_only": build_detailed_eval_report(vlm_recs),
        "stage_latency_ms": {k: _pstats(v) for k, v in stage_ms.items()},
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    manifest_lines = []
    if hyb_recs:
        hyb_p = out_dir / f"{prefix}_hybrid.jsonl"
        hyb_p.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in hyb_recs) + "\n", encoding="utf-8")
        report["hybrid_pipeline"] = build_detailed_eval_report(hyb_recs)
        manifest_lines.append(f"{hashlib.sha256(hyb_p.read_bytes()).hexdigest()}  {hyb_p.name}")
    out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_lines.insert(0, f"{hashlib.sha256(recs_p.read_bytes()).hexdigest()}  {recs_p.name}")
    manifest_lines.insert(0, f"{hashlib.sha256(out_p.read_bytes()).hexdigest()}  {out_p.name}")
    (out_dir / f"manifest_{prefix}.sha256").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    return report
