"""DEV-only regression & optimization benchmark: OCR v2 vs v1, batched_2560, canonical prompt, PDF IR."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _infer_batched(model: Any, processor: Any, imgs: list[Any], max_pixels: int, max_new_tokens: int, prompt: str) -> tuple[list[dict[str, Any]], float]:
    """Left-padded batched greedy decode across multiple bands/pages in one T4 pass."""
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
        decoded = processor.batch_decode(out_ids[:, in_len:], skip_special_tokens=True)
    finally:
        processor.tokenizer.padding_side = orig_side
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return [{"parsed": (p := parse_model_json(t))[0], "schema_valid": p[1], "raw_len": len(t)} for t in decoded], elapsed_ms


def _raw_v1_ocr_tokens(images: list[Any], lang: str = "vie+eng") -> tuple[list[Any], float]:
    """Legacy raw un-deskewed --psm 6 baseline for fair OCR v2 vs v1 dev comparison."""
    from document_ai.ocr_evidence import _parse_tesseract_tsv

    exe = shutil.which("tesseract")
    if not exe:
        return [], 0.0
    t0 = time.perf_counter()
    toks: list[Any] = []
    ident = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
    for pg, im in enumerate(images, start=1):
        buf = BytesIO()
        im.convert("RGB").save(buf, format="PNG")
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            tf.write(buf.getvalue())
            tmp = Path(tf.name)
        try:
            proc = subprocess.run([exe, str(tmp), "stdout", "-l", lang, "--psm", "6", "tsv"], capture_output=True, text=True, timeout=45, check=False)
            if proc.returncode == 0:
                pg_toks, _ = _parse_tesseract_tsv(proc.stdout, pg, 0.25, 1.0, ident, "v1")
                toks.extend(pg_toks)
        finally:
            tmp.unlink(missing_ok=True)
    return toks, round((time.perf_counter() - t0) * 1000.0, 2)


def _audit_ocr_cohort(data_root: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.evidence_audit import verify_pred_against_tokens
    from document_ai.ocr_evidence import extract_ocr_tokens_from_pages

    hdr_keys = ("invoice_number", "invoice_series", "invoice_date", "po_reference", "seller_tax_id", "subtotal_amount", "total_tax_amount", "total_amount")
    res: dict[str, Any] = {"v1_supported": 0, "v2_supported": 0, "total_fields": 0, "v1_ms": 0.0, "v2_ms": 0.0, "by_channel": {}}
    for row in rows:
        dd = data_root / "dev" / row["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"]]
        t1, ms1 = _raw_v1_ocr_tokens(imgs)
        t2, _, _, ms2 = extract_ocr_tokens_from_pages(imgs)
        ev1 = verify_pred_against_tokens(gold, t1, source_kind="tesseract_ocr", fields=hdr_keys)
        ev2 = verify_pred_against_tokens(gold, t2, source_kind="tesseract_ocr", fields=hdr_keys)
        ch = res["by_channel"].setdefault(row["channel"], {"n": 0, "v1_ok": 0, "v2_ok": 0, "total": 0})
        ch["n"] += 1
        res["v1_ms"] += ms1
        res["v2_ms"] += ms2
        for k in hdr_keys:
            if gold.get(k) in (None, ""):
                continue
            res["total_fields"] += 1
            ch["total"] += 1
            if ev1.get(k) and ev1[k].supported:
                res["v1_supported"] += 1
                ch["v1_ok"] += 1
            if ev2.get(k) and ev2[k].supported:
                res["v2_supported"] += 1
                ch["v2_ok"] += 1
    tot = max(1, res["total_fields"])
    res["v1_rate"] = round(res["v1_supported"] / tot, 4)
    res["v2_rate"] = round(res["v2_supported"] / tot, 4)
    return res


def _audit_pdf_ir_dev(data_root: Path, dev_rows: list[dict[str, Any]]) -> dict[str, Any]:
    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.eval.eval_helpers import pred_from_invoice_doc
    from document_ai.metrics import evaluate_predictions
    from document_ai.pdf_extractor import extract_from_digital_pdf

    recs: list[dict[str, Any]] = []
    for row in dev_rows:
        if row["channel"] != "digital":
            continue
        dd = data_root / "dev" / row["document_id"]
        pdf_p = dd / "invoice.pdf"
        if not pdf_p.is_file():
            continue
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        doc, ir = extract_from_digital_pdf(pdf_p.read_bytes(), row["document_id"])
        if not ir.pdf_text_trusted:
            continue
        pred = pred_from_invoice_doc(doc)
        recs.append({"gold": gold, "pred": pred, "schema_valid": bool(pred.get("invoice_number"))})
    return {"n": len(recs), "metrics": evaluate_predictions(recs) if recs else {}}


def main() -> None:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    subprocess.run(["apt-get", "update", "-qq"], check=False)
    subprocess.run(["apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-vie", "tesseract-ocr-eng"], check=False)

    work_src = Path("/tmp/vp_prof_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    shutil.copytree(sorted(Path("/kaggle/input").rglob("source_manifest.json"))[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, load_split_rows, locate_source_and_dataset
    from document_ai.metrics import evaluate_predictions
    from document_ai.multipage_merge import merge_page_extractions
    from document_ai.page_pipeline import PageExtractionConfig, crop_vertical_bands, extract_document_page_aware
    from document_ai.vlm_adapter import CANONICAL_EXTRACTION_PROMPT, EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_prof_data"))
    dev_rows = load_split_rows(data_root, "dev")
    pdf_dev = _audit_pdf_ir_dev(data_root, dev_rows)
    ocr_cohort = [r for r in dev_rows if r["channel"] == "scan"][:16] + [r for r in dev_rows if r["channel"] == "photo"][:16]
    ocr_ablation = _audit_ocr_cohort(data_root, ocr_cohort)
    print(f"DEV_OCR_ABLATION={json.dumps({'v1': ocr_ablation['v1_rate'], 'v2': ocr_ablation['v2_rate'], 'by_channel': ocr_ablation['by_channel']})}", flush=True)

    adapter_dir = str(sorted(Path("/kaggle/input").rglob("adapter_config.json"))[0].parent)
    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(str(c["repo_id"]) for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=1_572_864, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)

    def infer_fn(imgs: list[Any], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    mp_rows = [r for r in dev_rows if r["stratum"] == "multipage_invoices"][:3]
    seq_recs, bat2560_recs, seq_lats, bat2560_lats = [], [], [], []
    for row in mp_rows:
        dd = data_root / "dev" / row["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"]]
        cfg = PageExtractionConfig(max_pixels=1_048_576, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, segment_prompt=EXTRACTION_PROMPT)
        out_seq = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=2)
        seq_lats.append(float(out_seq["latency_ms"]))
        seq_recs.append({"gold": gold, "pred": out_seq["parsed"], "schema_valid": out_seq["schema_valid"]})

        bands = [im for _, im in crop_vertical_bands(imgs[0], 2, overlap_ratio=0.08)] + imgs[1:]
        res_b, ms_b = _infer_batched(model, processor, bands, 1_048_576, 2560, EXTRACTION_PROMPT)
        parts_b = [{**x["parsed"], "_page": 1 if i < 2 else 2} for i, x in enumerate(res_b) if x["schema_valid"]]
        bat2560_lats.append(ms_b)
        bat2560_recs.append({"gold": gold, "pred": merge_page_extractions(parts_b) if parts_b else {"line_items": []}, "schema_valid": len(parts_b) == len(bands)})
        print(f"[MP {row['document_id']}] seq={out_seq['latency_ms']:.0f}ms bat2560={ms_b:.0f}ms", flush=True)

    p_cohort = [r for r in dev_rows if r["channel"] == "digital" and r["stratum"] != "multipage_invoices"][:2] + [r for r in dev_rows if r["channel"] == "scan"][:2] + [r for r in dev_rows if r["channel"] == "photo"][:2]
    pr_base, pr_canon = [], []
    for row in p_cohort:
        dd = data_root / "dev" / row["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        imgs = [Image.open(dd / pg).convert("RGB") for pg in row["pages"][:1]]
        r0 = infer_qwen_vl(model, processor, imgs, max_pixels=1_048_576, max_new_tokens=2048, prompt=EXTRACTION_PROMPT)
        r1 = infer_qwen_vl(model, processor, imgs, max_pixels=1_048_576, max_new_tokens=2048, prompt=CANONICAL_EXTRACTION_PROMPT)
        pr_base.append({"gold": gold, "pred": r0["parsed"], "schema_valid": r0["schema_valid"]})
        pr_canon.append({"gold": gold, "pred": r1["parsed"], "schema_valid": r1["schema_valid"]})

    report = {
        "gate": "DEV-REGRESSION-AND-OPT-V3",
        "load_meta": load_meta,
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "pdf_ir_dev": pdf_dev,
        "ocr_evidence_v1_vs_v2": ocr_ablation,
        "multipage_baseline_seq": {"latency_ms": seq_lats, "metrics": evaluate_predictions(seq_recs)},
        "multipage_batched_2560": {"latency_ms": bat2560_lats, "metrics": evaluate_predictions(bat2560_recs)},
        "prompt_base_dev6": evaluate_predictions(pr_base),
        "prompt_canonical_dev6": evaluate_predictions(pr_canon),
    }
    rp = OUT_DIR / "dev_regression_v3.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps({"ocr_v1": ocr_ablation["v1_rate"], "ocr_v2": ocr_ablation["v2_rate"], "seq_lats": seq_lats, "bat2560_lats": bat2560_lats, "pdf_ir_n": pdf_dev["n"], "peak_vram_gb": report["peak_vram_gb"]}, indent=2), flush=True)


if __name__ == "__main__":
    main()
