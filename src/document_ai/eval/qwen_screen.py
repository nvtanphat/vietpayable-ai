"""Shared T4 screening runner for Qwen3-VL candidates and E1/E2 experiments."""

from __future__ import annotations

import gc
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from document_ai.eval.benchmark_helpers import (
    gold_view_from_canonical,
    locate_source_and_dataset,
    select_stratified_dev_cohort,
)
from document_ai.eval.error_analysis import evidence_support_from_text, summarize_with_taxonomy
from domain.config import load_yaml


def check_hf_license(repo_id: str) -> dict[str, Any]:
    """Fetch exact Hugging Face revision SHA, license tag, and gating status."""
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(repo_id)
        tags = list(getattr(info, "tags", []) or [])
        lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "unknown")
        return {"exists": True, "sha": getattr(info, "sha", "unknown"), "license": lic, "gated": bool(getattr(info, "gated", False))}
    except Exception as exc:
        return {"exists": False, "error": f"{type(exc).__name__}: {exc}"}


def _doc_source_text(doc_dir: Path, row: dict[str, Any]) -> str:
    if row.get("channel") == "digital" and (doc_dir / "invoice.pdf").is_file():
        from pypdf import PdfReader

        reader = PdfReader(str(doc_dir / "invoice.pdf"))
        return " ".join((p.extract_text() or "") for p in reader.pages)
    if (doc_dir / "annotations.json").is_file():
        ann = json.loads((doc_dir / "annotations.json").read_text(encoding="utf-8"))
        return " ".join(str(a.get("text", "")) for a in ann.get("fields", []))
    return ""


def _trainability_smoke(repo_id: str, max_pixels: int, sample_img: Any, target_json: str) -> dict[str, Any]:
    """Run one real NF4/FP16/SDPA LoRA forward/backward step + save/reload check on T4."""
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training

    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, load_qwen_vl

    out_dir = Path("/tmp/vp_smoke_adapter")
    try:
        model, processor, meta = load_qwen_vl(repo_id, max_pixels=max_pixels)
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
        model = get_peft_model(model, LoraConfig(
            r=8, lora_alpha=16, lora_dropout=0.05,
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj"], bias="none", task_type="CAUSAL_LM",
        ))
        model.train()
        trainable = [p for p in model.parameters() if p.requires_grad]
        for p in trainable:
            p.data = p.data.float()
        opt = torch.optim.AdamW(trainable, lr=5e-5)
        scaler = torch.amp.GradScaler("cuda")
        im, _, _ = resize_to_max_pixels(sample_img.convert("RGB"), max_pixels)
        msg = [{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": EXTRACTION_PROMPT}]}]
        prompt = processor.apply_chat_template(msg, tokenize=False, add_generation_prompt=True)
        full = prompt + target_json[:600]
        batch = processor(text=[full], images=[im], return_tensors="pt").to("cuda:0")
        labels = batch["input_ids"].clone()
        prompt_len = int(processor(text=[prompt], images=[im], return_tensors="pt")["input_ids"].shape[-1])
        labels[:, :prompt_len] = -100
        with torch.amp.autocast("cuda", dtype=torch.float16):
            loss = model(**batch, labels=labels).loss
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        loss_val = float(loss.detach().cpu())
        model.save_pretrained(str(out_dir))
        del model, opt, scaler
        gc.collect()
        torch.cuda.empty_cache()
        reloaded, _, _ = load_qwen_vl(repo_id, max_pixels=max_pixels, adapter_path=str(out_dir))
        ok = isinstance(reloaded, PeftModel) and loss_val == loss_val
        del reloaded
        gc.collect()
        torch.cuda.empty_cache()
        return {"ok": ok, "loss": round(loss_val, 4), "trainable_params": sum(p.numel() for p in trainable), "revision": meta["revision"]}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def eval_qwen_cohort(
    repo_id: str,
    data_root: Path,
    rows: list[dict[str, Any]],
    max_pixels: int,
    adaptive: bool = False,
    crops: bool = False,
) -> dict[str, Any]:
    """Evaluate a Qwen3-VL candidate across a stratified dev cohort with full taxonomy."""
    import cv2
    import numpy as np
    import torch
    from PIL import Image

    from document_ai.layout_crops import build_layout_views
    from document_ai.preprocessing import adaptive_preprocess
    from document_ai.vlm_adapter import infer_qwen_vl, load_qwen_vl

    if not torch.cuda.is_available():
        return {"status": "BLOCKED", "repo_id": repo_id, "error": "CUDA unavailable"}
    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    torch.cuda.reset_peak_memory_stats(0)
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels)

    records, lats, in_toks, out_toks, schema_ok = [], [], [], [], 0
    for i, row in enumerate(rows, start=1):
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        views: list[Image.Image] = []
        for pg_name in row["pages"][:2]:
            im = Image.open(dd / pg_name).convert("RGB")
            if adaptive:
                bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
                im = Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr).image_bgr, cv2.COLOR_BGR2RGB))
            views.extend(v.image for v in build_layout_views(im, enable_crops=crops, max_pixels=max_pixels))
        # Enforce aggregate visual pixel budget across multi-page/crop views.
        per_cap = max(180_000, max_pixels // max(1, len(views)))
        out = infer_qwen_vl(model, processor, views, max_pixels=per_cap, max_new_tokens=2048)
        lats.append(out["latency_ms"])
        in_toks.append(out["input_tokens"])
        out_toks.append(out["output_tokens"])
        schema_ok += int(out["schema_valid"])
        src_txt = _doc_source_text(dd, row)
        ev_map = evidence_support_from_text(out["parsed"], src_txt) if src_txt else {}
        records.append({
            "document_id": row["document_id"],
            "channel": row["channel"],
            "stratum": row["stratum"],
            "gold": gold_view_from_canonical(canon),
            "pred": out["parsed"],
            "evidence_supported": ev_map,
        })
        if i % 5 == 0 or i == len(rows):
            print(f"[{repo_id}] {i}/{len(rows)} last_ms={out['latency_ms']} schema={out['schema_valid']}", flush=True)

    lats.sort()
    peak = round(torch.cuda.max_memory_allocated(0) / (1024**3), 2)
    del model, processor
    gc.collect()
    torch.cuda.empty_cache()
    return {
        "status": "PASS",
        "load": load_meta,
        "taxonomy": summarize_with_taxonomy(records),
        "schema_validity_rate": round(schema_ok / max(1, len(rows)), 4),
        "p50_latency_ms": round(lats[len(lats) // 2], 1) if lats else 0.0,
        "p95_latency_ms": round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 1) if lats else 0.0,
        "avg_input_tokens": round(sum(in_toks) / max(1, len(in_toks)), 1),
        "avg_output_tokens": round(sum(out_toks) / max(1, len(out_toks)), 1),
        "peak_vram_gb": peak,
        "adaptive_prep": adaptive,
        "layout_crops": crops,
        "evaluated_doc_ids": [r["document_id"] for r in rows],
    }


def run_single_candidate_job(model_key: str, out_filename: str) -> None:
    """Entrypoint helper for parallel per-candidate Kaggle T4 screening kernels."""
    from PIL import Image

    t0 = time.perf_counter()
    _, data_root = locate_source_and_dataset(Path("/tmp/vp_q_src"), Path("/tmp/vp_q_data"))
    mcfg = load_yaml("configs/models.yaml")
    cand = next(c for c in mcfg["candidates"] if c["key"] == model_key)
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    dev_limit = int(os.environ.get("SCREEN_DEV_DOCS", str(mcfg["training_budget"]["screening_dev_docs"])))
    rows = select_stratified_dev_cohort(data_root, limit=dev_limit)
    hf_info = check_hf_license(str(cand["repo_id"]))
    result = eval_qwen_cohort(str(cand["repo_id"]), data_root, rows, max_pixels=max_pixels)
    sample_dd = data_root / rows[0]["split"] / rows[0]["document_id"]
    sample_im = Image.open(sample_dd / rows[0]["pages"][0]).convert("RGB")
    sample_canon = (sample_dd / "canonical.json").read_text(encoding="utf-8")
    train_smoke = _trainability_smoke(str(cand["repo_id"]), max_pixels, sample_im, sample_canon)
    report = {
        "gate": f"G2-SCREEN-{model_key.upper()}",
        "model_key": model_key,
        "repo_id": cand["repo_id"],
        "hf_info": hf_info,
        "dev_docs_evaluated": len(rows),
        "screening": result,
        "trainability_smoke": train_smoke,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out_dir = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
    rp = out_dir / out_filename
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
