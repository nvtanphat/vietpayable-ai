"""Targeted T4 dev check: verify EXTRACTION_PROMPT + 2-band overlap=0.08 & 1.57M photo fix."""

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


def main() -> None:
    t0 = time.perf_counter()
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    work_src = Path("/tmp/vp_mpv_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))

    import cv2
    import numpy as np
    import torch
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, locate_source_and_dataset, load_split_rows
    from document_ai.eval.error_analysis import evidence_support_from_text, summarize_with_taxonomy
    from document_ai.eval.sft_trainer import _doc_source_text
    from document_ai.page_pipeline import PageExtractionConfig, extract_document_page_aware
    from document_ai.preprocessing import adaptive_preprocess
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl, load_qwen_vl
    from domain.config import load_yaml

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_mpv_data"))
    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent)
    adapter_sha = hashlib.sha256((Path(adapter_dir) / "adapter_model.safetensors").read_bytes()).hexdigest()

    by_id = {r["document_id"]: r for r in load_split_rows(data_root, "dev")}
    mp_ids = ["DEV-02002", "DEV-02008", "DEV-02014", "DEV-02044", "DEV-02062"]
    ph_ids = ["DEV-02011", "DEV-02017", "DEV-02077", "DEV-02083", "DEV-02089"]

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=1_572_864, adapter_path=adapter_dir, load_in_4bit=False, merge_adapter=True)

    def infer_fn(imgs: list[Image.Image], mpix: int, mtok: int, prompt: str) -> dict[str, Any]:
        return infer_qwen_vl(model, processor, imgs, max_pixels=mpix, max_new_tokens=mtok, prompt=prompt)

    def eval_group(ids: list[str], cfg: PageExtractionConfig, bands: int, deskew: bool) -> dict[str, Any]:
        recs, per_doc = [], []
        for did in ids:
            row = by_id[did]
            dd = data_root / "dev" / did
            canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
            imgs = []
            for pg in row["pages"]:
                im = Image.open(dd / pg).convert("RGB")
                if deskew:
                    bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
                    im = Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr, allow_clahe=False).image_bgr, cv2.COLOR_BGR2RGB))
                imgs.append(im)
            out = extract_document_page_aware(imgs, infer_fn, cfg, proactive_multipage_bands=bands)
            src_txt = _doc_source_text(dd, row)
            recs.append({
                "document_id": did, "channel": row["channel"], "stratum": row["stratum"],
                "gold": gold_view_from_canonical(canon), "pred": out["parsed"],
                "evidence_supported": evidence_support_from_text(out["parsed"], src_txt) if src_txt else {},
            })
            per_doc.append({
                "doc": did, "lines": len(out["parsed"].get("line_items") or []),
                "schema_valid": out["schema_valid"], "latency_ms": out["latency_ms"],
                "flags": out["merge_flags"],
                "tax_id": out["parsed"].get("seller_tax_id"),
                "gold_tax_id": canon["seller"]["tax_id"],
            })
            print(f"[{did}] lines={per_doc[-1]['lines']} lat={out['latency_ms']:.0f}ms flags={out['merge_flags']}", flush=True)
        return {"taxonomy": summarize_with_taxonomy(recs), "per_doc": per_doc}

    cfg_mp = PageExtractionConfig(max_pixels=1_048_576, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2, segment_prompt=EXTRACTION_PROMPT)
    res_mp = eval_group(mp_ids, cfg_mp, bands=2, deskew=False)
    cfg_ph = PageExtractionConfig(max_pixels=1_572_864, single_pass_max_tokens=2048, segment_max_tokens=2560, overlap_ratio=0.08, max_split_depth=2, segment_prompt=EXTRACTION_PROMPT)
    res_ph = eval_group(ph_ids, cfg_ph, bands=2, deskew=True)

    report = {
        "gate": "MP-VERIFY-FIX",
        "adapter_sha256": adapter_sha,
        "load_meta": load_meta,
        "multipage_extraction_prompt_2band": res_mp,
        "phone_photos_1572k_cubic_deskew": res_ph,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "mp_verify_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(f"DONE elapsed={report['elapsed_seconds']}s gpu_h={report['elapsed_gpu_hours']}", flush=True)


if __name__ == "__main__":
    main()
