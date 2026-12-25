"""Phase E Kaggle T4 shardable evaluation: VLM-only + hybrid pipeline on dev (100) / test (200)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _bootstrap() -> Path:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    work_src = Path("/tmp/vp_eval_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_eval_data"))
    return data_root


def _eval_hybrid_doc(dd: Path, row: dict[str, Any], vlm_pred: dict[str, Any]) -> tuple[dict[str, Any], str, bool]:
    from document_ai.pdf_extractor import extract_from_digital_pdf
    from domain.financial import verify_invoice_arithmetic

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
                "line_items": [{"row_id": ln.row_id, "sku": ln.sku.normalized, "quantity": ln.quantity.normalized, "unit_price": ln.unit_price.normalized, "line_amount": ln.line_amount.normalized, "vat_rate": ln.vat_rate.normalized} for ln in doc.line_items],
            }
            return pred, "digital_pdf", True
    return vlm_pred, f"vlm_{row['channel']}", False


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, load_split_rows
    from document_ai.eval.detailed_report import build_detailed_eval_report
    from document_ai.eval.error_analysis import evidence_support_from_text
    from document_ai.eval.sft_trainer import _doc_source_text
    from document_ai.page_pipeline import PageExtractionConfig, extract_document_page_aware
    from document_ai.preprocessing import adaptive_preprocess
    from document_ai.vlm_adapter import infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml

    split_name = os.environ.get("EVAL_SPLIT", "dev")
    shard_idx = int(os.environ.get("EVAL_SHARD_IDX", "0"))
    shard_total = int(os.environ.get("EVAL_SHARD_TOTAL", "1"))
    use_deskew = os.environ.get("EVAL_DESKEW", "0") == "1"
    max_pixels = int(os.environ.get("EVAL_MAX_PIXELS", "1048576"))
    proactive_bands = int(os.environ.get("EVAL_MP_BANDS", "2"))

    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if adapters else None
    adapter_sha = hashlib.sha256((Path(adapter_dir) / "adapter_model.safetensors").read_bytes()).hexdigest() if adapter_dir else None

    rows = sorted(load_split_rows(data_root, split_name), key=lambda r: str(r["document_id"]))
    shard_rows = [r for i, r in enumerate(rows) if i % shard_total == shard_idx]
    print(f"FULL_EVAL split={split_name} shard={shard_idx}/{shard_total} docs={len(shard_rows)} adapter={adapter_sha}", flush=True)

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)

    def infer_fn(imgs: list[Image.Image], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    cfg = PageExtractionConfig(max_pixels=max_pixels, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2)
    vlm_recs, hyb_recs, lats = [], [], []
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
        out = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=proactive_bands)
        lats.append(float(out["latency_ms"]))
        ev_ok = evidence_support_from_text(out["parsed"], src_txt) if src_txt else {}
        trunc = any(bool(c.get("truncated")) for c in out.get("calls", []))
        base_rec = {
            "document_id": row["document_id"], "channel": row["channel"], "stratum": row["stratum"],
            "layout_family": row.get("layout_family", "unknown"), "test_cohort": row.get("test_cohort", "all"),
            "page_count": len(row["pages"]), "gold": gold, "pred": out["parsed"],
            "schema_valid": bool(out["schema_valid"]), "truncated": trunc,
            "evidence_supported": ev_ok, "latency_ms": float(out["latency_ms"]),
            "confidence": 0.96 if (out["schema_valid"] and ev_ok and all(ev_ok.values())) else 0.4,
            "auto_ready": False,
        }
        vlm_recs.append(base_rec)
        h_pred, h_route, h_auto = _eval_hybrid_doc(dd, row, out["parsed"])
        hyb_recs.append({**base_rec, "pred": h_pred, "route": h_route, "auto_ready": h_auto, "confidence": 0.99 if h_auto else base_rec["confidence"]})
        if idx % 10 == 0 or idx == len(shard_rows):
            print(f"[EVAL {idx}/{len(shard_rows)}] elapsed={time.perf_counter()-t0:.1f}s last_lat={out['latency_ms']:.0f}ms", flush=True)

    s_lats = sorted(lats)
    n = max(1, len(s_lats))
    report = {
        "gate": f"PHASE-E-EVAL-{split_name.upper()}-{shard_idx}OF{shard_total}",
        "split": split_name, "shard_idx": shard_idx, "shard_total": shard_total,
        "load_meta": load_meta, "adapter_sha256": adapter_sha,
        "use_deskew": use_deskew, "max_pixels": max_pixels, "mp_bands": proactive_bands,
        "vlm_only": build_detailed_eval_report(vlm_recs),
        "hybrid_pipeline": build_detailed_eval_report(hyb_recs),
        "vlm_latency_ms": {"p50": round(s_lats[n // 2], 1), "p95": round(s_lats[min(n - 1, int(n * 0.95))], 1)},
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out_p = OUT_DIR / f"full_eval_{split_name}_{shard_idx}of{shard_total}.json"
    out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    recs_p = OUT_DIR / f"full_eval_{split_name}_{shard_idx}of{shard_total}_records.jsonl"
    recs_p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in vlm_recs) + "\n", encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(
        f"{hashlib.sha256(out_p.read_bytes()).hexdigest()}  {out_p.name}\n"
        f"{hashlib.sha256(recs_p.read_bytes()).hexdigest()}  {recs_p.name}\n",
        encoding="utf-8",
    )
    print(f"DONE elapsed={report['elapsed_seconds']}s gpu_h={report['elapsed_gpu_hours']}", flush=True)


if __name__ == "__main__":
    main()
