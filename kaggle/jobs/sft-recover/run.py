"""Phase D Kaggle T4 job: warm-start QLoRA on 600 unseen train docs + unclipped multipage bands."""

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
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _bootstrap() -> Path:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    work_src = Path("/tmp/vp_sft_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_sft_data"))
    return data_root


def _build_recovery_schedule(data_root: Path, seed: int, max_mp_docs: int) -> list[dict[str, Any]]:
    """Select the 600 train docs skipped by v1 deadline plus unclipped multipage band slices."""
    from document_ai.eval.benchmark_helpers import load_split_rows

    train_rows = load_split_rows(data_root, "train")
    random.Random(seed).shuffle(train_rows)
    seen_1400 = train_rows[:1400]
    unseen_600 = train_rows[1400:]

    tasks: list[dict[str, Any]] = []
    # Include all non-multipage unseen docs first (494 single-page), prioritizing photo/scan/complex.
    single_unseen = [r for r in unseen_600 if r["stratum"] != "multipage_invoices"]
    priority = {"phone_photos": 0, "low_quality_scans": 1, "complex_tables": 2, "hard_cases_exceptions": 3, "standard_electronic": 4}
    single_unseen.sort(key=lambda r: priority.get(str(r["stratum"]), 9))
    for r in single_unseen:
        tasks.append({"kind": "single_page", "row": r})

    # Add unclipped page/band tasks from ALL multipage invoices (unseen first, then previously skipped).
    mp_pool = [r for r in unseen_600 if r["stratum"] == "multipage_invoices"] + [r for r in seen_1400 if r["stratum"] == "multipage_invoices"]
    for r in mp_pool[:max_mp_docs]:
        tasks.append({"kind": "multipage_bands", "row": r})

    # Interleave multipage bands evenly with single-page docs so optimizer sees balanced batches.
    single_tasks = [t for t in tasks if t["kind"] == "single_page"]
    mp_tasks = [t for t in tasks if t["kind"] == "multipage_bands"]
    rng = random.Random(seed + 7)
    rng.shuffle(single_tasks)
    rng.shuffle(mp_tasks)
    merged: list[dict[str, Any]] = []
    s_i = m_i = 0
    while s_i < len(single_tasks) or m_i < len(mp_tasks):
        if s_i < len(single_tasks):
            merged.append(single_tasks[s_i])
            s_i += 1
        if s_i < len(single_tasks):
            merged.append(single_tasks[s_i])
            s_i += 1
        if m_i < len(mp_tasks):
            merged.append(mp_tasks[m_i])
            m_i += 1
    return merged


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_json_target, load_split_rows
    from document_ai.eval.sft_segments import build_band_sft_examples
    from document_ai.eval.sft_trainer import (
        build_prompt_target_sft_tensors,
        freeze_vision_tower,
        log_progress,
        save_full_checkpoint,
    )
    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, load_qwen_vl
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    ql, budget = mcfg["qlora_defaults"], mcfg["training_budget"]
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    max_pixels = int(os.environ.get("TRAIN_MAX_PIXELS", "786432"))
    max_seq = int(os.environ.get("TRAIN_MAX_SEQ_TOKENS", "3072"))
    max_mp_docs = int(os.environ.get("TRAIN_MAX_MP_DOCS", "82"))
    deadline_sec = int(os.environ.get("TRAIN_DEADLINE_SECONDS", "6000"))
    bands_p1 = int(os.environ.get("TRAIN_MP_BANDS_P1", "3"))
    lr = float(os.environ.get("TRAIN_LR", "2e-5"))
    grad_accum = int(ql["gradient_accumulation_steps"])
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    warm_adapter = str(adapters[0].parent) if adapters else None
    assert warm_adapter, "Expected promoted G3 adapter for warm-start recovery"

    schedule = _build_recovery_schedule(data_root, int(budget["seed"]), max_mp_docs)
    dev_sel = load_split_rows(data_root, "dev", subset="selection")
    print(f"RECOVERY_SCHEDULE total_docs={len(schedule)} warm_adapter={warm_adapter} dev_sel={len(dev_sel)}", flush=True)

    torch.cuda.init()
    _ = torch.empty(1, device="cuda:0")
    torch.cuda.reset_peak_memory_stats(0)
    # Warm-start (new training contract with segment targets + lower LR; NOT optimizer resume).
    base_model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels, load_in_4bit=True)
    base_model = prepare_model_for_kbit_training(base_model, use_gradient_checkpointing=bool(ql["gradient_checkpointing"]))
    base_model.config.use_cache = False
    try:
        model = PeftModel.from_pretrained(base_model, warm_adapter, is_trainable=True)
        init_mode = "warm_start_from_g3_adapter"
    except Exception:
        model = get_peft_model(base_model, LoraConfig(
            r=int(ql["lora_r"]), lora_alpha=int(ql["lora_alpha"]), lora_dropout=float(ql["lora_dropout"]),
            target_modules=list(ql["target_modules"]), bias="none", task_type="CAUSAL_LM",
        ))
        init_mode = "fresh_lora_fallback"
    model.config.use_cache = False
    if hasattr(model, "gradient_checkpointing_enable"):
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    vision_audit = freeze_vision_tower(model)
    model.train()
    trainable = [p for p in model.parameters() if p.requires_grad]
    for p in trainable:
        p.data = p.data.float()
    opt = torch.optim.AdamW(trainable, lr=lr)
    scaler = torch.amp.GradScaler("cuda")
    opt.zero_grad()

    losses: list[float] = []
    skipped_long = 0
    steps_done = 0
    examples_seen = 0
    docs_seen = 0
    single_seen = 0
    mp_seen = 0
    mp_band_examples = 0

    for doc_i, task in enumerate(schedule, start=1):
        if time.perf_counter() - t0 > deadline_sec:
            print(f"Reached deadline at doc_i={doc_i}; saving checkpoint.", flush=True)
            break
        row = task["row"]
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        if task["kind"] == "single_page":
            im = resize_to_max_pixels(Image.open(dd / row["pages"][0]).convert("RGB"), max_pixels)[0]
            ex_list = [(im, EXTRACTION_PROMPT, gold_json_target(canon))]
            single_seen += 1
        else:
            raw_exs = build_band_sft_examples(dd, row["pages"], canon, bands_for_page_1=bands_p1, overlap_ratio=0.06)
            ex_list = [(resize_to_max_pixels(im, max_pixels)[0], pr, tg) for im, pr, tg in raw_exs]
            mp_seen += 1
            mp_band_examples += len(ex_list)

        for im, pr, tg in ex_list:
            if time.perf_counter() - t0 > deadline_sec:
                break
            batch, labels, too_long = build_prompt_target_sft_tensors(processor, [im], pr, tg, max_seq)
            if too_long:
                skipped_long += 1
                continue
            with torch.amp.autocast("cuda", dtype=torch.float16):
                out = model(**batch, labels=labels)
                loss = out.loss / grad_accum
            if not torch.isfinite(loss):
                raise RuntimeError(f"Non-finite loss at doc {doc_i}: {loss}")
            scaler.scale(loss).backward()
            lval = float(out.loss.detach().cpu())
            del out, loss, batch, labels
            if task["kind"] == "multipage_bands":
                torch.cuda.empty_cache()
            losses.append(lval)
            examples_seen += 1
            if examples_seen % grad_accum == 0:
                scaler.step(opt)
                scaler.update()
                opt.zero_grad()
                steps_done += 1
            if examples_seen % 50 == 0 or examples_seen == 10:
                log_progress(examples_seen, len(schedule), lval, t0)
        docs_seen = doc_i

    if examples_seen % grad_accum != 0 and examples_seen > 0:
        scaler.step(opt)
        scaler.update()
        opt.zero_grad()
        steps_done += 1

    ckpt = save_full_checkpoint(
        model, opt, scaler,
        {"sample_idx": docs_seen, "docs_seen": docs_seen, "examples_seen": examples_seen, "step": steps_done, "init_mode": init_mode},
        OUT_DIR, "recovered",
    )
    report = {
        "gate": "PHASE-D-WARM-START-RECOVERY",
        "init_mode": init_mode,
        "warm_adapter": warm_adapter,
        "load_meta": load_meta,
        "vision_audit": vision_audit,
        "docs_seen": docs_seen,
        "single_page_docs_seen": single_seen,
        "multipage_docs_seen": mp_seen,
        "multipage_band_examples": mp_band_examples,
        "examples_seen": examples_seen,
        "skipped_over_max_seq": skipped_long,
        "optimizer_steps": steps_done,
        "lr": lr,
        "loss_first_20_avg": round(sum(losses[:20]) / max(1, len(losses[:20])), 4),
        "loss_last_20_avg": round(sum(losses[-20:]) / max(1, len(losses[-20:])), 4),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "checkpoint": ckpt,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out = OUT_DIR / "sft_recover_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
