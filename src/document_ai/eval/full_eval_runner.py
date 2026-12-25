"""Reusable Phase E shardable evaluation runner for VLM-only + hybrid pipeline."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from document_ai.eval.benchmark_helpers import gold_view_from_canonical, load_split_rows
from document_ai.eval.detailed_report import build_detailed_eval_report
from document_ai.eval.error_analysis import evidence_support_from_text
from document_ai.eval.sft_trainer import _doc_source_text
from document_ai.page_pipeline import PageExtractionConfig, extract_document_page_aware
from document_ai.pdf_extractor import extract_from_digital_pdf
from document_ai.preprocessing import adaptive_preprocess
from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
from domain.config import load_yaml
from domain.financial import verify_invoice_arithmetic


def _pstats(vals: list[float]) -> dict[str, float]:
    sv = sorted(vals)
    m = max(1, len(sv))
    return {"n": float(len(sv)), "p50": round(sv[m // 2], 1), "p95": round(sv[min(m - 1, int(m * 0.95))], 1)}


def _eval_hybrid_doc(dd: Path, row: dict[str, Any], vlm_pred: dict[str, Any]) -> tuple[dict[str, Any], str, bool]:
    if row["channel"] == "digital" and (dd / "invoice.pdf").is_file():
        doc, ir = extract_from_digital_pdf((dd / "invoice.pdf").read_bytes(), row["document_id"])
        fin = verify_invoice_arithmetic(doc)
        if ir.pdf_text_trusted and fin.valid:
            pred = {
                "invoice_number": doc.invoice_number.normalized,
                "invoice_date": doc.invoice_date.normalized,
                "seller_tax_id": doc.seller_tax_id.normalized,
                "subtotal_amount": doc.subtotal_amount.normalized,
                "total_tax_amount": doc.total_tax_amount.normalized,
                "total_amount": doc.total_amount.normalized,
                "line_items": [
                    {
                        "row_id": ln.row_id, "sku": ln.sku.normalized, "quantity": ln.quantity.normalized,
                        "unit_price": ln.unit_price.normalized, "line_amount": ln.line_amount.normalized,
                        "vat_rate": ln.vat_rate.normalized,
                    }
                    for ln in doc.line_items
                ],
            }
            return pred, "digital_pdf", True
    return vlm_pred, f"vlm_{row['channel']}", False


def _stratified_shard(rows: list[dict[str, Any]], shard_idx: int, shard_total: int) -> list[dict[str, Any]]:
    """Assign each stratum round-robin across shards so multipage docs balance evenly."""
    by_s: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(rows, key=lambda x: str(x["document_id"])):
        by_s.setdefault(str(r.get("stratum", "")), []).append(r)
    ordered: list[dict[str, Any]] = []
    for sk in sorted(by_s):
        ordered.extend(by_s[sk])
    return [r for i, r in enumerate(ordered) if i % shard_total == shard_idx]


def run_eval_shard(
    data_root: Path,
    out_dir: Path,
    split_name: str,
    shard_idx: int,
    shard_total: int,
    adapter_dir: str | None,
    use_deskew: bool = True,
    max_pixels: int = 1_048_576,
    proactive_bands: int = 2,
    photo_max_pixels: int = 1_572_864,
) -> dict[str, Any]:
    """Run one deterministic shard of Phase E evaluation and write report + manifest."""
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    t0 = time.perf_counter()
    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(str(c["repo_id"]) for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    adapter_sha = hashlib.sha256((Path(adapter_dir) / "adapter_model.safetensors").read_bytes()).hexdigest() if adapter_dir else None
    rows = load_split_rows(data_root, split_name)
    shard_rows = _stratified_shard(rows, shard_idx, shard_total)
    print(f"FULL_EVAL split={split_name} shard={shard_idx}/{shard_total} docs={len(shard_rows)} adapter={adapter_sha}", flush=True)

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    load_pix = max(max_pixels, photo_max_pixels)
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=load_pix, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)
    Path(f"/tmp/vp_eval_loaded_{split_name}_{shard_idx}of{shard_total}.flag").write_text("ok", encoding="utf-8")

    def infer_fn(imgs: list[Any], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    vlm_recs, hyb_recs, lats = [], [], []
    by_ch_lat: dict[str, list[float]] = {}
    by_cx_lat: dict[str, list[float]] = {}
    cfg_mp_bands = proactive_bands
    for idx, row in enumerate(shard_rows, start=1):
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        gold = gold_view_from_canonical(canon)
        src_txt = _doc_source_text(dd, row)
        imgs = []
        for pg in row["pages"]:
            im = Image.open(dd / pg).convert("RGB")
            if use_deskew and row["channel"] in ("scan", "photo"):
                bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
                im = Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr, allow_clahe=False).image_bgr, cv2.COLOR_BGR2RGB))
            imgs.append(im)
        doc_pix = photo_max_pixels if row["channel"] in ("scan", "photo") else max_pixels
        cfg = PageExtractionConfig(
            max_pixels=doc_pix,
            single_pass_max_tokens=2048,
            segment_max_tokens=2560,
            overlap_ratio=0.08,
            max_split_depth=2,
            segment_prompt=EXTRACTION_PROMPT,
        )
        out = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=cfg_mp_bands)
        lat = float(out["latency_ms"])
        lats.append(lat)
        by_ch_lat.setdefault(str(row["channel"]), []).append(lat)
        lc = len(gold.get("line_items", []))
        cx = "lines_1_6" if lc <= 6 else ("lines_7_20" if lc <= 20 else "lines_21_plus")
        by_cx_lat.setdefault(cx, []).append(lat)
        ev_ok = evidence_support_from_text(out["parsed"], src_txt) if src_txt else {}
        trunc = any(bool(c.get("truncated")) for c in out.get("calls", []))
        base_rec = {
            "document_id": row["document_id"], "channel": row["channel"], "stratum": row["stratum"],
            "layout_family": row.get("layout_family", "unknown"), "test_cohort": row.get("test_cohort", "all"),
            "page_count": len(row["pages"]), "gold": gold, "pred": out["parsed"],
            "schema_valid": bool(out["schema_valid"]), "truncated": trunc,
            "evidence_supported": ev_ok, "latency_ms": lat,
            "confidence": 0.96 if (out["schema_valid"] and ev_ok and all(ev_ok.values())) else 0.4,
            "auto_ready": False,
        }
        vlm_recs.append(base_rec)
        h_pred, h_route, h_auto = _eval_hybrid_doc(dd, row, out["parsed"])
        h_ev = (
            dict.fromkeys(("invoice_number", "invoice_date", "seller_tax_id", "subtotal_amount", "total_tax_amount", "total_amount"), True)
            if h_auto
            else ev_ok
        )
        hyb_recs.append({**base_rec, "pred": h_pred, "route": h_route, "auto_ready": h_auto, "evidence_supported": h_ev, "confidence": 0.99 if h_auto else base_rec["confidence"]})
        if idx % 10 == 0 or idx == len(shard_rows):
            print(f"[EVAL S{shard_idx} {idx}/{len(shard_rows)}] elapsed={time.perf_counter()-t0:.1f}s last_lat={lat:.0f}ms", flush=True)

    report = {
        "gate": f"PHASE-E-EVAL-{split_name.upper()}-{shard_idx}OF{shard_total}",
        "split": split_name, "shard_idx": shard_idx, "shard_total": shard_total,
        "load_meta": load_meta, "adapter_sha256": adapter_sha,
        "use_deskew": use_deskew, "max_pixels": max_pixels, "mp_bands": proactive_bands,
        "vlm_only": build_detailed_eval_report(vlm_recs),
        "hybrid_pipeline": build_detailed_eval_report(hyb_recs),
        "vlm_latency_ms": _pstats(lats),
        "vlm_latency_by_channel_ms": {k: _pstats(v) for k, v in sorted(by_ch_lat.items())},
        "vlm_latency_by_complexity_ms": {k: _pstats(v) for k, v in sorted(by_cx_lat.items())},
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out_p = out_dir / f"full_eval_{split_name}_{shard_idx}of{shard_total}.json"
    out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    recs_p = out_dir / f"full_eval_{split_name}_{shard_idx}of{shard_total}_records.jsonl"
    recs_p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in vlm_recs) + "\n", encoding="utf-8")
    hyb_p = out_dir / f"full_eval_{split_name}_{shard_idx}of{shard_total}_hybrid.jsonl"
    hyb_p.write_text("\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in hyb_recs) + "\n", encoding="utf-8")
    (out_dir / f"manifest_{split_name}_{shard_idx}of{shard_total}.sha256").write_text(
        f"{hashlib.sha256(out_p.read_bytes()).hexdigest()}  {out_p.name}\n"
        f"{hashlib.sha256(recs_p.read_bytes()).hexdigest()}  {recs_p.name}\n"
        f"{hashlib.sha256(hyb_p.read_bytes()).hexdigest()}  {hyb_p.name}\n",
        encoding="utf-8",
    )
    print(f"DONE S{shard_idx} elapsed={report['elapsed_seconds']}s gpu_h={report['elapsed_gpu_hours']}", flush=True)
    return report
