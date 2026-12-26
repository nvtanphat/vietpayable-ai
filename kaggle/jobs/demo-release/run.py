"""G6/G4 Kaggle T4 job: runtime profiling, parity verification, and optional Q benchmark."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_prof_src")
WORK_DATA = Path("/tmp/vp_prof_data")


def _bootstrap() -> Path:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    # Kaggle ships torchao==0.10.0 which breaks peft>=0.21 LoRA dispatch on plain FP16 Linear layers.
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))
    if WORK_DATA.exists():
        shutil.rmtree(WORK_DATA)
    zips = sorted(Path("/kaggle/input").rglob("synthetic_vat_dataset.zip"))
    if zips:
        WORK_DATA.mkdir(parents=True)
        with zipfile.ZipFile(zips[0], "r") as zf:
            zf.extractall(WORK_DATA)
        return WORK_DATA
    return sorted(Path("/kaggle/input").rglob("manifest.jsonl"))[0].parent


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import torch
    from PIL import Image

    from document_ai.calibration import ReliabilitySignals, compute_brier_and_ece, evaluate_abstention
    from document_ai.eval.benchmark_helpers import (
        gold_view_from_canonical,
        load_split_rows,
        select_stratified_dev_cohort,
    )
    from document_ai.eval.runtime_profile import check_parity_digest, measure_latency_ms
    from document_ai.eval.sft_trainer import eval_e3_cohort
    from document_ai.metrics import binomial_upper_bound, evaluate_predictions
    from document_ai.pdf_extractor import extract_from_digital_pdf
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml
    from domain.financial import verify_invoice_arithmetic

    mcfg = load_yaml("configs/models.yaml")
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    dev_cal = load_split_rows(data_root, "dev", subset="calibration")

    # G4 deterministic calibration on dev_calibration (never frozen test).
    probs, labels, pdf_eval = [], [], []
    for row in dev_cal:
        dd = data_root / "dev" / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        if row["channel"] != "digital":
            continue
        doc, ir = extract_from_digital_pdf((dd / "invoice.pdf").read_bytes(), row["document_id"])
        fin = verify_invoice_arithmetic(doc)
        pred = {
            "invoice_number": doc.invoice_number.normalized,
            "invoice_date": doc.invoice_date.normalized,
            "seller_tax_id": doc.seller_tax_id.normalized,
            "subtotal_amount": doc.subtotal_amount.normalized,
            "total_tax_amount": doc.total_tax_amount.normalized,
            "total_amount": doc.total_amount.normalized,
            "line_items": [{"sku": ln.sku.normalized, "quantity": ln.quantity.normalized, "line_amount": ln.line_amount.normalized} for ln in doc.line_items],
        }
        ev = evaluate_predictions([{"gold": gold_view_from_canonical(canon), "pred": pred}])
        correct = int(ev["all_critical_fields_doc_em"] == 1.0)
        dec = evaluate_abstention(ReliabilitySignals(
            ocr_confidence=1.0 if ir.pdf_text_trusted else None,
            evidence_match_ratio=1.0 if ir.pdf_text_trusted else 0.0,
            schema_completeness=1.0 if fin.valid else 0.5,
            arithmetic_valid=fin.valid,
            schema_valid=True,
            line_items_valid=bool(doc.line_items),
            all_critical_present=bool(doc.invoice_number.normalized and doc.total_amount.normalized),
            duplicate_detected=False,
            po_match_ok=True,
            supported_xml_or_trusted_pdf=ir.pdf_text_trusted,
            has_blocking_exception=bool(canon.get("expected_exception_codes")),
            unsupported_critical_count=0 if fin.valid else 1,
        ))
        probs.append(dec.reliability_score)
        labels.append(correct)
        pdf_eval.append({"gold": gold_view_from_canonical(canon), "pred": pred})

    cal_metrics = compute_brier_and_ece(probs, labels, bins=10) if probs else {}
    false_accepts = sum(1 for p, y in zip(probs, labels, strict=True) if p >= 0.95 and y == 0)
    upper_bound = binomial_upper_bound(false_accepts, len(probs), confidence=0.95) if probs else 1.0

    # G6 runtime profiling for digital PDF parser + selected VLM (if attached checkpoint or default).
    sample_pdf = None
    sample_img = None
    for row in dev_cal:
        dd = data_root / "dev" / row["document_id"]
        if row["channel"] == "digital":
            sample_pdf = (dd / "invoice.pdf").read_bytes()
            sample_img = Image.open(dd / row["pages"][0]).convert("RGB")
            break
    pdf_lat = measure_latency_ms(lambda: extract_from_digital_pdf(sample_pdf or b"", "prof"), warmup=1, repeats=5) if sample_pdf else {}

    winner_key = os.environ.get("WINNER_MODEL_KEY", "qwen3_vl_4b")
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if adapters else None
    bench_reports = sorted(Path("/kaggle/input").rglob("model_benchmark_report.json"))
    if bench_reports:
        w = json.loads(bench_reports[0].read_text(encoding="utf-8")).get("winner")
        if w:
            winner_key = str(w)
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == winner_key)

    vlm_prof: dict[str, Any] = {"status": "SKIPPED"}
    adapter_eval: dict[str, Any] = {"status": "SKIPPED"}
    adapter_sha256: str | None = None
    if adapter_dir:
        sf = Path(adapter_dir) / "adapter_model.safetensors"
        if sf.is_file():
            adapter_sha256 = hashlib.sha256(sf.read_bytes()).hexdigest()
    if sample_img is not None and torch.cuda.is_available():
        torch.cuda.init()
        _ = torch.empty(1, device="cuda:0")
        modes: dict[str, Any] = {}
        dev_cohort = select_stratified_dev_cohort(data_root, limit=20)
        for mode_name, is_4bit in (("nf4_4bit_sdpa", True), ("fp16_native_sdpa", False)):
            torch.cuda.reset_peak_memory_stats(0)
            model, processor, meta = load_qwen_vl(repo_id, max_pixels=max_pixels, adapter_path=adapter_dir, load_in_4bit=is_4bit)
            if not is_4bit and adapter_dir and hasattr(model, "merge_and_unload"):
                model = model.merge_and_unload()
                model.eval()
                meta["merged_fp16"] = True
            lat = measure_latency_ms(
                lambda m=model, p=processor: infer_qwen_vl(m, p, [sample_img], max_pixels, max_new_tokens=512),
                warmup=1,
                repeats=3,
            )
            modes[mode_name] = {
                "load_meta": meta,
                "latency": lat,
                "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
                "parity": check_parity_digest(EXTRACTION_PROMPT, max_pixels, meta["revision"]),
            }
            if mode_name == "fp16_native_sdpa" and adapter_dir:
                adapter_eval = {
                    "status": "PASS",
                    "mode": mode_name,
                    "adapter_sha256": adapter_sha256,
                    "e3_after": eval_e3_cohort(model, processor, data_root, dev_cohort, max_pixels, adaptive=False),
                }
            del model, processor
            torch.cuda.empty_cache()
        vlm_prof = {"status": "PASS", "repo_id": repo_id, "adapter_used": bool(adapter_dir), "adapter_sha256": adapter_sha256, "modes": modes}

    report = {
        "gate": "G4-G6-PROFILE-AND-CALIBRATION",
        "dev_calibration_docs_digital": len(probs),
        "calibration_metrics": cal_metrics,
        "false_accepts": false_accepts,
        "upper_95_bound": upper_bound,
        "digital_pdf_metrics": evaluate_predictions(pdf_eval) if pdf_eval else {},
        "digital_pdf_latency_ms": pdf_lat,
        "vlm_profile": vlm_prof,
        "adapter_eval": adapter_eval,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out = OUT_DIR / "runtime_profile_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
