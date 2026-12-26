"""Phase 3 T4 profiling & latency optimization ablation on DEV split only (never frozen test)."""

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


def _infer_batched(model: Any, processor: Any, imgs: list[Any], max_pixels: int, max_new_tokens: int, prompt: str) -> tuple[list[dict[str, Any]], float]:
    """Run left-padded batched greedy decoding across multiple bands/pages in one T4 pass."""
    import torch

    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.vlm_adapter import parse_model_json

    t0 = time.perf_counter()
    capped = [resize_to_max_pixels(im.convert("RGB"), max_pixels)[0] for im in imgs]
    texts = [
        processor.apply_chat_template([{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": prompt}]}], tokenize=False, add_generation_prompt=True)
        for im in capped
    ]
    orig_side = processor.tokenizer.padding_side
    processor.tokenizer.padding_side = "left"
    try:
        inputs = processor(text=texts, images=capped, padding=True, return_tensors="pt").to("cuda:0")
        in_len = int(inputs["input_ids"].shape[-1])
        with torch.inference_mode(), torch.amp.autocast("cuda", dtype=torch.float16):
            out_ids = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
        gen = out_ids[:, in_len:]
        decoded = processor.batch_decode(gen, skip_special_tokens=True)
    finally:
        processor.tokenizer.padding_side = orig_side
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    results = []
    for txt in decoded:
        parsed, ok = parse_model_json(txt)
        results.append({"parsed": parsed, "schema_valid": ok, "raw_len": len(txt)})
    return results, elapsed_ms


def main() -> None:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    subprocess.run(["apt-get", "update", "-qq"], check=False)
    subprocess.run(["apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-vie", "tesseract-ocr-eng"], check=False)

    work_src = Path("/tmp/vp_prof_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, locate_source_and_dataset, load_split_rows
    from document_ai.eval.eval_helpers import eval_hybrid_digital_pdf, extract_independent_tokens
    from document_ai.metrics import evaluate_predictions
    from document_ai.multipage_merge import merge_page_extractions
    from document_ai.page_pipeline import PageExtractionConfig, crop_vertical_bands, extract_document_page_aware
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_prof_data"))
    adapter_dir = str(sorted(Path("/kaggle/input").rglob("adapter_config.json"))[0].parent)
    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(str(c["repo_id"]) for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=1_572_864, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)

    dev_rows = load_split_rows(data_root, "dev")
    mp_rows = [r for r in dev_rows if r["stratum"] == "multipage_invoices"][:3]
    photo_rows = [r for r in dev_rows if r["channel"] == "photo"][:2]

    # Measure stage-by-stage baseline (sequential bands) vs batched multi-band decode on multipage dev docs.
    def infer_fn(imgs: list[Any], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    seq_recs, bat_recs, bat_786_recs, pdf_ms_list = [], [], [], []
    seq_lats, bat_lats, bat_786_lats = [], [], []
    for row in mp_rows:
        dd = data_root / "dev" / row["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"]]
        _, _, _, ocr_ms = extract_independent_tokens(dd, row, imgs)
        hyb = eval_hybrid_digital_pdf(dd, row)
        if hyb is not None:
            pdf_ms_list.append(hyb[4])

        # Baseline sequential (1,048,576 px, 2-band p1 + full p2)
        cfg = PageExtractionConfig(max_pixels=1_048_576, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, segment_prompt=EXTRACTION_PROMPT)
        out_seq = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=2)
        seq_lats.append(float(out_seq["latency_ms"]))
        seq_recs.append({"gold": gold, "pred": out_seq["parsed"], "schema_valid": out_seq["schema_valid"]})

        # Candidate OPT-1: Batched 3-view decode (2 bands of p1 + p2 in one generate() call @ 1,048,576 px)
        bands = [im for _, im in crop_vertical_bands(imgs[0], 2, overlap_ratio=0.08)] + imgs[1:]
        res_bat, bat_ms = _infer_batched(model, processor, bands, 1_048_576, 2048, EXTRACTION_PROMPT)
        parts_b = [{**x["parsed"], "_page": 1 if i < 2 else 2} for i, x in enumerate(res_bat) if x["schema_valid"]]
        merged_b = merge_page_extractions(parts_b) if parts_b else {"line_items": []}
        bat_lats.append(bat_ms)
        bat_recs.append({"gold": gold, "pred": merged_b, "schema_valid": len(parts_b) == len(bands)})

        # Candidate OPT-2: Batched 3-view decode @ 786,432 px (lower visual tokens)
        res_786, b786_ms = _infer_batched(model, processor, bands, 786_432, 2048, EXTRACTION_PROMPT)
        parts_786 = [{**x["parsed"], "_page": 1 if i < 2 else 2} for i, x in enumerate(res_786) if x["schema_valid"]]
        merged_786 = merge_page_extractions(parts_786) if parts_786 else {"line_items": []}
        bat_786_lats.append(b786_ms)
        bat_786_recs.append({"gold": gold, "pred": merged_786, "schema_valid": len(parts_786) == len(bands)})

        print(f"[PROF {row['document_id']}] seq={out_seq['latency_ms']:.0f}ms bat1M={bat_ms:.0f}ms bat786k={b786_ms:.0f}ms ocr={ocr_ms:.0f}ms", flush=True)

    photo_prof = []
    for row in photo_rows:
        dd = data_root / "dev" / row["document_id"]
        imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"]]
        _, ocr_c, src_k, ocr_ms = extract_independent_tokens(dd, row, imgs)
        res_p = infer_qwen_vl(model, processor, imgs, max_pixels=1_572_864, max_new_tokens=2048, prompt=EXTRACTION_PROMPT)
        photo_prof.append({"doc": row["document_id"], "ocr_source": src_k, "ocr_conf": ocr_c, "ocr_ms": ocr_ms, "vlm_ms": res_p["latency_ms"], "in_tok": res_p["input_tokens"], "out_tok": res_p["output_tokens"]})

    report = {
        "gate": "PHASE-3-RUNTIME-PROFILE-DEV",
        "load_meta": load_meta,
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "digital_pdf_ir_ms": pdf_ms_list,
        "multipage_baseline_seq": {"latency_ms": seq_lats, "metrics": evaluate_predictions(seq_recs)},
        "multipage_batched_1048k": {"latency_ms": bat_lats, "metrics": evaluate_predictions(bat_recs)},
        "multipage_batched_786k": {"latency_ms": bat_786_lats, "metrics": evaluate_predictions(bat_786_recs)},
        "photo_profile": photo_prof,
    }
    rp = OUT_DIR / "runtime_profile_phase3.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps({"peak_vram_gb": report["peak_vram_gb"], "seq_lats": seq_lats, "bat_lats": bat_lats, "bat_786_lats": bat_786_lats, "pdf_ms": pdf_ms_list}, indent=2), flush=True)


if __name__ == "__main__":
    main()
