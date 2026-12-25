"""G2 Kaggle T4 job: screen 4 candidates, run E1/E2 & oracle diagnostics on dev_selection."""

from __future__ import annotations

import gc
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
WORK_SRC = Path("/tmp/vp_bench_src")
WORK_DATA = Path("/tmp/vp_bench_data")


def _bootstrap() -> Path:
    pkgs = ["bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "reportlab", "openpyxl"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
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


def _check_hf_license(repo_id: str) -> dict[str, Any]:
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(repo_id)
        tags = list(getattr(info, "tags", []) or [])
        lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "unknown")
        return {"exists": True, "sha": getattr(info, "sha", "unknown"), "license": lic, "gated": bool(getattr(info, "gated", False))}
    except Exception as exc:
        return {"exists": False, "error": f"{type(exc).__name__}: {exc}"}


def _doc_to_pred(doc: Any) -> dict[str, Any]:
    return {
        "invoice_number": doc.invoice_number.normalized,
        "invoice_date": doc.invoice_date.normalized,
        "seller_tax_id": doc.seller_tax_id.normalized,
        "subtotal_amount": doc.subtotal_amount.normalized,
        "total_tax_amount": doc.total_tax_amount.normalized,
        "total_amount": doc.total_amount.normalized,
        "line_items": [{"sku": ln.sku.normalized, "quantity": ln.quantity.normalized, "line_amount": ln.line_amount.normalized} for ln in doc.line_items],
    }


def _eval_oracles(data_root: Path, dev_rows: list[dict[str, Any]]) -> dict[str, Any]:
    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.metrics import evaluate_predictions
    from document_ai.pdf_extractor import extract_from_digital_pdf
    from domain.xml_parser import parse_invoice_xml

    xml_recs, pdf_recs = [], []
    for row in dev_rows:
        dd = data_root / row["split"] / row["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        xml_recs.append({"gold": gold, "pred": _doc_to_pred(parse_invoice_xml((dd / "invoice.xml").read_bytes(), row["document_id"]))})
        if row["channel"] == "digital":
            pdoc, _ = extract_from_digital_pdf((dd / "invoice.pdf").read_bytes(), row["document_id"])
            pdf_recs.append({"gold": gold, "pred": _doc_to_pred(pdoc)})
    return {"xml_parser_dev": evaluate_predictions(xml_recs), "digital_pdf_ir_dev": evaluate_predictions(pdf_recs) if pdf_recs else {"documents": 0}}


def _eval_vlm(repo_id: str, data_root: Path, rows: list[dict[str, Any]], max_pixels: int, adaptive: bool, crops: bool) -> dict[str, Any]:
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.layout_crops import build_layout_views
    from document_ai.metrics import evaluate_predictions
    from document_ai.preprocessing import adaptive_preprocess
    from document_ai.vlm_adapter import infer_qwen_vl, load_qwen_vl

    if not torch.cuda.is_available():
        return {"status": "BLOCKED", "repo_id": repo_id, "error": "CUDA unavailable"}
    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    torch.cuda.reset_peak_memory_stats(0)
    try:
        model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels)
    except Exception as exc:
        return {"status": "BLOCKED", "repo_id": repo_id, "error": f"{type(exc).__name__}: {exc}"}

    preds, lats, in_toks, schema_ok = [], [], [], 0
    for row in rows:
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        im = Image.open(dd / row["pages"][0]).convert("RGB")
        if adaptive:
            bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
            im = Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr).image_bgr, cv2.COLOR_BGR2RGB))
        views = [v.image for v in build_layout_views(im, enable_crops=crops, max_pixels=max_pixels)]
        per_cap = max(200_000, max_pixels // len(views))
        out = infer_qwen_vl(model, processor, views, max_pixels=per_cap, max_new_tokens=768)
        lats.append(out["latency_ms"])
        in_toks.append(out["input_tokens"])
        schema_ok += int(out["schema_valid"])
        preds.append({"gold": gold_view_from_canonical(canon), "pred": out["parsed"]})

    lats.sort()
    peak = round(torch.cuda.max_memory_allocated(0) / (1024**3), 2)
    del model, processor
    gc.collect()
    torch.cuda.empty_cache()
    return {
        "status": "PASS",
        "load": load_meta,
        "metrics": evaluate_predictions(preds),
        "schema_validity_rate": round(schema_ok / max(1, len(rows)), 4),
        "p50_latency_ms": round(lats[len(lats) // 2], 1) if lats else 0.0,
        "p95_latency_ms": round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 1) if lats else 0.0,
        "avg_input_tokens": round(sum(in_toks) / max(1, len(in_toks)), 1),
        "peak_vram_gb": peak,
        "adaptive_prep": adaptive,
        "layout_crops": crops,
    }


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    from document_ai.eval.benchmark_helpers import load_split_rows
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    dev_rows = load_split_rows(data_root, "dev", subset="selection")[:20]

    eligibility = {
        c["key"]: {**c, "hf_info": _check_hf_license(c["repo_id"]) if c["architecture_type"] != "modular" else {"note": "PaddleOCR GitHub repo"}}
        for c in mcfg["candidates"]
    }
    oracles = _eval_oracles(data_root, dev_rows)
    screening: dict[str, Any] = {}
    for cand in mcfg["candidates"]:
        key = str(cand["key"])
        if cand["architecture_type"] == "vlm":
            screening[key] = _eval_vlm(str(cand["repo_id"]), data_root, dev_rows, max_pixels, False, False)
        else:
            screening[key] = {"status": "BLOCKED", "reason": "Requires verified PaddlePaddle CUDA 13 runtime & trainer compatibility", "hf_info": eligibility[key]["hf_info"]}

    passed = [(k, v) for k, v in screening.items() if v.get("status") == "PASS"]
    winner = e1 = e2 = None
    if passed:
        passed.sort(key=lambda kv: (kv[1]["metrics"]["line_item_f1"], kv[1]["metrics"]["critical_em_macro"], -kv[1]["p50_latency_ms"]), reverse=True)
        winner = passed[0][0]
        w_repo = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == winner)
        e1 = _eval_vlm(w_repo, data_root, dev_rows[:12], max_pixels, True, False)
        e2 = _eval_vlm(w_repo, data_root, dev_rows[:12], max_pixels, False, True)

    report = {
        "gate": "G2-MODEL-BENCHMARK",
        "dev_docs_evaluated": len(dev_rows),
        "eligibility": eligibility,
        "oracles": oracles,
        "screening": screening,
        "winner": winner,
        "E1_adaptive_preprocessing": e1,
        "E2_layout_crops": e2,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out = OUT_DIR / "model_benchmark_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
