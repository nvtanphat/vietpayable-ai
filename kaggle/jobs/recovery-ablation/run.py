"""Phase B/C Kaggle T4 controlled ablation: page-aware bands, prompts, deskew, and resolution."""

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
    # Remove Kaggle's preinstalled torchao==0.10.0 so peft LoRA dispatch works on FP16 Linear layers.
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    work_src = Path("/tmp/vp_rec_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_rec_data"))
    return data_root


def _eval_records(rows: list[dict[str, Any]], preds: list[dict[str, Any]], lats: list[float], data_root: Path) -> dict[str, Any]:
    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.eval.error_analysis import evidence_support_from_text, summarize_with_taxonomy
    from document_ai.eval.sft_trainer import _doc_source_text

    recs = []
    schema_hits = 0
    for row, pr in zip(rows, preds, strict=True):
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        src_txt = _doc_source_text(dd, row)
        schema_hits += int(bool(pr["schema_valid"]))
        recs.append({
            "document_id": row["document_id"],
            "channel": row["channel"],
            "stratum": row["stratum"],
            "gold": gold_view_from_canonical(canon),
            "pred": pr["parsed"],
            "evidence_supported": evidence_support_from_text(pr["parsed"], src_txt) if src_txt else {},
        })
    s_lats = sorted(lats)
    n = max(1, len(rows))
    return {
        "taxonomy": summarize_with_taxonomy(recs),
        "schema_validity_rate": round(schema_hits / n, 4),
        "p50_latency_ms": round(s_lats[len(s_lats) // 2], 1) if s_lats else 0.0,
        "p95_latency_ms": round(s_lats[min(len(s_lats) - 1, int(len(s_lats) * 0.95))], 1) if s_lats else 0.0,
        "per_doc": [
            {
                "document_id": r["document_id"],
                "stratum": r["stratum"],
                "channel": r["channel"],
                "schema_valid": bool(p["schema_valid"]),
                "latency_ms": round(lat, 1),
                "line_count_pred": len(p["parsed"].get("line_items") or []),
                "merge_flags": p.get("merge_flags", []),
                "calls": p.get("calls", []),
                "pred_totals": {k: p["parsed"].get(k) for k in ("invoice_number", "invoice_date", "seller_tax_id", "subtotal_amount", "total_tax_amount", "total_amount")},
            }
            for r, p, lat in zip(rows, preds, lats, strict=True)
        ],
    }


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import load_split_rows
    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.page_pipeline import SEGMENT_PROMPT, PageExtractionConfig, extract_document_page_aware
    from document_ai.preprocessing import adaptive_preprocess
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if adapters else None
    adapter_sha = hashlib.sha256((Path(adapter_dir) / "adapter_model.safetensors").read_bytes()).hexdigest() if adapter_dir else None

    pool = sorted(load_split_rows(data_root, "dev", subset="selection"), key=lambda r: str(r["document_id"]))
    by_s: dict[str, list[dict[str, Any]]] = {}
    for r in pool:
        by_s.setdefault(str(r["stratum"]), []).append(r)
    cohort = (
        by_s.get("multipage_invoices", [])[:3]
        + by_s.get("phone_photos", [])[:3]
        + by_s.get("low_quality_scans", [])[:2]
        + by_s.get("complex_tables", [])[:2]
        + by_s.get("standard_electronic", [])[:2]
    )
    img_only = [r for r in cohort if r["stratum"] in ("phone_photos", "low_quality_scans")]
    mp_only = [r for r in cohort if r["stratum"] == "multipage_invoices"]

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=1_572_864, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)

    def infer_fn(imgs: list[Image.Image], max_pix: int, max_tok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=max_pix, max_new_tokens=max_tok, prompt=prompt)

    def load_pages(row: dict[str, Any], deskew_only: bool = False) -> list[Image.Image]:
        dd = data_root / row["split"] / row["document_id"]
        out = []
        for pg in row["pages"]:
            im = Image.open(dd / pg).convert("RGB")
            if deskew_only:
                bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
                res = adaptive_preprocess(bgr, allow_clahe=False)
                im = Image.fromarray(cv2.cvtColor(res.image_bgr, cv2.COLOR_BGR2RGB))
            out.append(im)
        return out

    # B0: Baseline single-pass (reproduces truncation on multipage)
    b0_preds, b0_lats = [], []
    for r in cohort:
        views = [resize_to_max_pixels(im, max(180_000, 1_048_576 // min(2, len(r["pages"]))))[0] for im in load_pages(r)[:2]]
        res = infer_qwen_vl(model, processor, views, max_pixels=1_048_576 // len(views), max_new_tokens=2048, prompt=EXTRACTION_PROMPT)
        b0_preds.append(res)
        b0_lats.append(res["latency_ms"])
    exp_b0 = _eval_records(cohort, b0_preds, b0_lats, data_root)
    print(f"B0_OVERALL={json.dumps(exp_b0['taxonomy']['overall'])}", flush=True)

    # B1: Page-aware overlapping bands + SEGMENT_PROMPT
    cfg_b1 = PageExtractionConfig(max_pixels=1_048_576, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2, segment_prompt=SEGMENT_PROMPT)
    b1_preds, b1_lats = [], []
    for r in cohort:
        res = extract_document_page_aware(load_pages(r), infer_fn, cfg_b1, proactive_multipage_bands=2)
        b1_preds.append(res)
        b1_lats.append(res["latency_ms"])
    exp_b1 = _eval_records(cohort, b1_preds, b1_lats, data_root)
    print(f"B1_OVERALL={json.dumps(exp_b1['taxonomy']['overall'])}", flush=True)

    # B2: Same bands on multipage using EXTRACTION_PROMPT (tests prompt-shift vs adapter training)
    cfg_b2 = PageExtractionConfig(max_pixels=1_048_576, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2, segment_prompt=EXTRACTION_PROMPT)
    b2_preds, b2_lats = [], []
    for r in mp_only:
        res = extract_document_page_aware(load_pages(r), infer_fn, cfg_b2, proactive_multipage_bands=2)
        b2_preds.append(res)
        b2_lats.append(res["latency_ms"])
    exp_b2 = _eval_records(mp_only, b2_preds, b2_lats, data_root)
    print(f"B2_MP={json.dumps(exp_b2['taxonomy']['overall'])}", flush=True)

    # C1: Deskew-only (NO CLAHE) on phone_photos + low_quality_scans
    c1_preds, c1_lats = [], []
    for r in img_only:
        res = infer_qwen_vl(model, processor, load_pages(r, deskew_only=True)[:1], max_pixels=1_048_576, max_new_tokens=2048, prompt=EXTRACTION_PROMPT)
        c1_preds.append(res)
        c1_lats.append(res["latency_ms"])
    exp_c1 = _eval_records(img_only, c1_preds, c1_lats, data_root)
    print(f"C1_DESKEW={json.dumps(exp_c1['taxonomy']['overall'])}", flush=True)

    # C2: Higher resolution 1.57M px RGB on phone_photos + low_quality_scans
    c2_preds, c2_lats = [], []
    for r in img_only:
        res = infer_qwen_vl(model, processor, load_pages(r)[:1], max_pixels=1_572_864, max_new_tokens=2048, prompt=EXTRACTION_PROMPT)
        c2_preds.append(res)
        c2_lats.append(res["latency_ms"])
    exp_c2 = _eval_records(img_only, c2_preds, c2_lats, data_root)
    print(f"C2_HIRES={json.dumps(exp_c2['taxonomy']['overall'])}", flush=True)

    report = {
        "gate": "PHASE-BC-RECOVERY-ABLATION",
        "load_meta": load_meta,
        "adapter_sha256": adapter_sha,
        "cohort_ids": [r["document_id"] for r in cohort],
        "B0_single_pass": exp_b0,
        "B1_page_aware_segment_prompt": exp_b1,
        "B2_multipage_extraction_prompt": exp_b2,
        "C1_deskew_only_no_clahe": exp_c1,
        "C2_hires_1572k_rgb": exp_c2,
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out = OUT_DIR / "phase_bc_ablation_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(f"DONE elapsed={report['elapsed_seconds']}s gpu_h={report['elapsed_gpu_hours']}", flush=True)


if __name__ == "__main__":
    main()
