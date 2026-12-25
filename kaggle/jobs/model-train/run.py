"""G3 Kaggle T4 job: QLoRA NF4/FP16 SFT (smoke 32 -> pilot 500 -> main <=2000) & E3."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _bootstrap() -> Path:
    pkgs = ["bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    work_src = Path("/tmp/vp_train_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_train_data"))
    return data_root


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training

    from document_ai.eval.benchmark_helpers import load_split_rows, select_stratified_dev_cohort
    from document_ai.eval.sft_trainer import (
        build_sft_tensors,
        eval_e3_cohort,
        freeze_vision_tower,
        log_progress,
        save_full_checkpoint,
        should_promote,
    )
    from document_ai.vlm_adapter import load_qwen_vl
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    ql, budget = mcfg["qlora_defaults"], mcfg["training_budget"]
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    max_seq_tokens = int(os.environ.get("TRAIN_MAX_SEQ_TOKENS", "4096"))
    deadline_sec = int(os.environ.get("TRAIN_DEADLINE_SECONDS", "10800"))
    adaptive_prep = os.environ.get("TRAIN_ADAPTIVE_PREP", "0") == "1"
    winner_key = os.environ.get("WINNER_MODEL_KEY", "qwen3_vl_4b")
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == winner_key)

    train_rows = load_split_rows(data_root, "train")
    random.Random(int(budget["seed"])).shuffle(train_rows)
    dev_cohort = select_stratified_dev_cohort(data_root, limit=20)
    max_samples = min(len(train_rows), int(os.environ.get("TRAIN_MAX_SAMPLES", str(budget["main_max_originals"]))))
    smoke_n, pilot_n = int(budget["smoke_originals"]), int(budget["pilot_originals"])

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    torch.cuda.reset_peak_memory_stats(0)
    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels)
    e3_before = eval_e3_cohort(model, processor, data_root, dev_cohort, max_pixels, adaptive=adaptive_prep)
    print(f"E3_BEFORE={json.dumps(e3_before['taxonomy']['overall'])}", flush=True)

    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=bool(ql["gradient_checkpointing"]))
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        r=int(ql["lora_r"]), lora_alpha=int(ql["lora_alpha"]), lora_dropout=float(ql["lora_dropout"]),
        target_modules=list(ql["target_modules"]), bias="none", task_type="CAUSAL_LM",
    ))
    vision_audit = freeze_vision_tower(model) if bool(ql["freeze_vision_encoder"]) else {"vision_frozen_params": 0}
    model.train()
    trainable = [p for p in model.parameters() if p.requires_grad]
    # FP32 LoRA master params keep GradScaler.unscale_() valid on T4 SM 7.5.
    for p in trainable:
        p.data = p.data.float()
    opt = torch.optim.AdamW(trainable, lr=float(ql["learning_rate"]))
    scaler = torch.amp.GradScaler("cuda")
    grad_accum = int(ql["gradient_accumulation_steps"])

    opt.zero_grad()
    losses, ckpts, steps_done, skipped_long, sample_idx = [], [], 0, 0, 0
    for idx, row in enumerate(train_rows[:max_samples], start=1):
        if time.perf_counter() - t0 > deadline_sec:
            print(f"Reached deadline at idx={idx}; saving safe checkpoint.", flush=True)
            break
        sample_idx = idx
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        batch, labels, too_long = build_sft_tensors(processor, dd, row["pages"], canon, max_pixels, max_seq_tokens, adaptive=adaptive_prep)
        if too_long:
            skipped_long += 1
            continue
        with torch.amp.autocast("cuda", dtype=torch.float16):
            out = model(**batch, labels=labels)
            loss = out.loss / grad_accum
        if not torch.isfinite(loss):
            raise RuntimeError(f"Non-finite loss at sample {idx}: {loss}")
        scaler.scale(loss).backward()
        lval = float(out.loss.detach().cpu())
        losses.append(lval)
        if len(losses) % grad_accum == 0 or idx == max_samples:
            scaler.step(opt)
            scaler.update()
            opt.zero_grad()
            steps_done += 1
        if idx % 25 == 0 or idx == smoke_n:
            log_progress(idx, max_samples, lval, t0)
        if idx == smoke_n:
            ckpts.append(save_full_checkpoint(model, opt, scaler, {"sample_idx": idx, "step": steps_done}, OUT_DIR, "smoke"))
        elif idx == pilot_n:
            ckpts.append(save_full_checkpoint(model, opt, scaler, {"sample_idx": idx, "step": steps_done}, OUT_DIR, "pilot"))

    if steps_done > 0 and len(losses) % grad_accum != 0:
        scaler.step(opt)
        scaler.update()
        opt.zero_grad()
    ckpts.append(save_full_checkpoint(model, opt, scaler, {"sample_idx": sample_idx, "step": steps_done}, OUT_DIR, "main"))
    # Re-enable KV cache and turn off gradient checkpointing so E3_after generation runs at full speed.
    if hasattr(model, "gradient_checkpointing_disable"):
        model.gradient_checkpointing_disable()
    model.config.use_cache = True
    model.eval()
    e3_after = eval_e3_cohort(model, processor, data_root, dev_cohort, max_pixels, adaptive=adaptive_prep)
    print(f"E3_AFTER={json.dumps(e3_after['taxonomy']['overall'])}", flush=True)
    report = {
        "gate": "G3-MODEL-TRAIN",
        "winner_key": winner_key,
        "repo_id": repo_id,
        "adaptive_prep": adaptive_prep,
        "load_meta": load_meta,
        "vision_audit": vision_audit,
        "samples_seen": len(losses),
        "samples_skipped_over_max_seq": skipped_long,
        "max_seq_tokens": max_seq_tokens,
        "optimizer_steps": steps_done,
        "loss_first_10_avg": round(sum(losses[:10]) / max(1, len(losses[:10])), 4),
        "loss_last_10_avg": round(sum(losses[-10:]) / max(1, len(losses[-10:])), 4),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "checkpoints": ckpts,
        "E3_before": e3_before,
        "E3_after": e3_after,
        "promoted": should_promote(e3_before, e3_after),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out_path = OUT_DIR / "model_train_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out_path.read_bytes()).hexdigest()}  {out_path.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
