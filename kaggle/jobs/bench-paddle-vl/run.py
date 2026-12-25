"""Dedicated T4 kernel: G2 screening of pinned PaddleOCR-VL-1.8 on 10 HTML v5 dev docs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_pvl_src")
WORK_DATA = Path("/tmp/vp_pvl_data")
REV = "7ce6ff8e4aac449e61f6086641912161b09216ae"


def main() -> None:
    t0 = time.perf_counter()
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "PyYAML", "pydantic", "pydantic-settings", "defusedxml"], check=True)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)

    import torch
    from PIL import Image
    from transformers import AutoModelForCausalLM, AutoProcessor

    from document_ai.eval.benchmark_helpers import (
        gold_view_from_canonical,
        locate_source_and_dataset,
        select_stratified_dev_cohort,
    )
    from document_ai.eval.error_analysis import (
        evidence_support_from_text,
        parse_kv_from_ocr_text,
        summarize_with_taxonomy,
    )

    _, data_root = locate_source_and_dataset(WORK_SRC, WORK_DATA)
    cohort = select_stratified_dev_cohort(data_root, limit=10)
    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    torch.cuda.reset_peak_memory_stats(0)
    proc = AutoProcessor.from_pretrained("PaddlePaddle/PaddleOCR-VL-1.8", revision=REV, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        "PaddlePaddle/PaddleOCR-VL-1.8", revision=REV, trust_remote_code=True,
        dtype=torch.float16, device_map={"": 0},
    )
    model.eval()
    recs, lats = [], []
    for i, r in enumerate(cohort, start=1):
        dd = data_root / "dev" / r["document_id"]
        gold = gold_view_from_canonical(json.loads((dd / "canonical.json").read_text(encoding="utf-8")))
        im = Image.open(dd / r["pages"][0]).convert("RGB")
        msgs = [{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": "OCR:"}]}]
        inp = proc.apply_chat_template(msgs, tokenize=True, add_generation_prompt=True, return_dict=True, return_tensors="pt").to("cuda:0")
        ts = time.perf_counter()
        with torch.inference_mode():
            out = model.generate(**inp, max_new_tokens=512)
        lat_ms = (time.perf_counter() - ts) * 1000.0
        lats.append(lat_ms)
        txt = proc.batch_decode(out[:, inp["input_ids"].shape[-1]:], skip_special_tokens=True)[0]
        pred = parse_kv_from_ocr_text(txt)
        recs.append({
            "document_id": r["document_id"], "channel": r["channel"], "stratum": r["stratum"],
            "gold": gold, "pred": pred, "evidence_supported": evidence_support_from_text(pred, txt),
        })
        print(f"[PaddleOCR-VL-1.8] {i}/{len(cohort)} lat_ms={lat_ms:.1f}", flush=True)

    lats.sort()
    n = max(1, len(lats))
    report = {
        "gate": "G2-SCREEN-PADDLEOCR-VL-18",
        "repo_id": "PaddlePaddle/PaddleOCR-VL-1.8",
        "revision": REV,
        "license": "apache-2.0",
        "dev_docs_evaluated": len(recs),
        "evaluated_doc_ids": [r["document_id"] for r in cohort],
        "taxonomy": summarize_with_taxonomy(recs),
        "p50_latency_ms": round(lats[n // 2], 1),
        "p95_latency_ms": round(lats[min(n - 1, int(n * 0.95))], 1),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "paddleocr_vl_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
