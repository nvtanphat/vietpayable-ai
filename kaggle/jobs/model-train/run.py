"""G3 Kaggle T4 job: QLoRA NF4/FP16 SFT (smoke 32 -> pilot 500 -> main <=2000) with resume & E3."""

from __future__ import annotations

import hashlib
import json
import os
import random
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
WORK_SRC = Path("/tmp/vp_train_src")
WORK_DATA = Path("/tmp/vp_train_data")


def _bootstrap() -> Path:
    pkgs = ["bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl"]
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


def _eval_model(model: Any, processor: Any, data_root: Path, rows: list[dict[str, Any]], max_pixels: int) -> dict[str, Any]:
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical
    from document_ai.metrics import evaluate_predictions
    from document_ai.vlm_adapter import infer_qwen_vl

    preds, schema_hits = [], 0
    for row in rows:
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        res = infer_qwen_vl(model, processor, [Image.open(dd / row["pages"][0]).convert("RGB")], max_pixels=max_pixels, max_new_tokens=2048)
        schema_hits += int(res["schema_valid"])
        preds.append({"gold": gold_view_from_canonical(canon), "pred": res["parsed"]})
    metrics = evaluate_predictions(preds)
    metrics["schema_validity_rate"] = round(schema_hits / max(1, len(rows)), 4)
    return metrics


def _save_ckpt(model: Any, opt: Any, scaler: Any, step: int, stage: str) -> dict[str, str]:
    import torch

    ckpt_dir = OUT_DIR / "checkpoints" / stage
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(ckpt_dir / "adapter"))
    state_path = ckpt_dir / "trainer_state.pt"
    torch.save({
        "step": step,
        "optimizer": opt.state_dict(),
        "scaler": scaler.state_dict(),
        "rng": torch.get_rng_state(),
        "cuda_rng": torch.cuda.get_rng_state(0),
    }, state_path)
    return {"stage": stage, "adapter_dir": str(ckpt_dir / "adapter"), "state_sha256": hashlib.sha256(state_path.read_bytes()).hexdigest()}


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_json_target, load_split_rows
    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.vlm_adapter import EXTRACTION_PROMPT, load_qwen_vl
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    ql, budget = mcfg["qlora_defaults"], mcfg["training_budget"]
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    deadline_sec = int(os.environ.get("TRAIN_DEADLINE_SECONDS", "12600"))

    bench_reports = sorted(Path("/kaggle/input").rglob("model_benchmark_report.json"))
    winner_key = os.environ.get("WINNER_MODEL_KEY", "qwen3_vl_4b")
    if bench_reports:
        bdata = json.loads(bench_reports[0].read_text(encoding="utf-8"))
        if bdata.get("winner"):
            winner_key = str(bdata["winner"])
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == winner_key)

    train_rows = load_split_rows(data_root, "train")
    dev_sel = load_split_rows(data_root, "dev", subset="selection")[:20]
    random.Random(int(budget["seed"])).shuffle(train_rows)

    model, processor, load_meta = load_qwen_vl(repo_id, max_pixels=max_pixels)
    e3_before = _eval_model(model, processor, data_root, dev_sel, max_pixels)

    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=bool(ql["gradient_checkpointing"]))
    model = get_peft_model(model, LoraConfig(
        r=int(ql["lora_r"]), lora_alpha=int(ql["lora_alpha"]), lora_dropout=float(ql["lora_dropout"]),
        target_modules=list(ql["target_modules"]), bias="none", task_type="CAUSAL_LM",
    ))
    model.train()
    trainable = [p for p in model.parameters() if p.requires_grad]
    # Keep LoRA master weights FP32 so GradScaler.unscale_() works cleanly on T4 SM 7.5.
    for p in trainable:
        p.data = p.data.float()
    opt = torch.optim.AdamW(trainable, lr=float(ql["learning_rate"]))
    scaler = torch.amp.GradScaler("cuda")
    grad_accum = int(ql["gradient_accumulation_steps"])
    max_samples = min(len(train_rows), int(os.environ.get("TRAIN_MAX_SAMPLES", str(budget["main_max_originals"]))))
    smoke_n, pilot_n = int(budget["smoke_originals"]), int(budget["pilot_originals"])

    opt.zero_grad()
    losses, ckpts, steps_done = [], [], 0
    for idx, row in enumerate(train_rows[:max_samples], start=1):
        if time.perf_counter() - t0 > deadline_sec:
            break
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        im, _, _ = resize_to_max_pixels(Image.open(dd / row["pages"][0]).convert("RGB"), max_pixels)
        user_msg = [{"role": "user", "content": [{"type": "image", "image": im}, {"type": "text", "text": EXTRACTION_PROMPT}]}]
        prompt_text = processor.apply_chat_template(user_msg, tokenize=False, add_generation_prompt=True)
        full_text = prompt_text + gold_json_target(canon) + (processor.tokenizer.eos_token or "")
        prompt_len = int(processor(text=[prompt_text], images=[im], return_tensors="pt")["input_ids"].shape[-1])
        batch = processor(text=[full_text], images=[im], return_tensors="pt").to("cuda:0")
        labels = batch["input_ids"].clone()
        labels[:, :prompt_len] = -100
        with torch.amp.autocast("cuda", dtype=torch.float16):
            out = model(**batch, labels=labels)
            loss = out.loss / grad_accum
        if not torch.isfinite(loss):
            raise RuntimeError(f"Non-finite loss at sample {idx}: {loss}")
        scaler.scale(loss).backward()
        losses.append(float(out.loss.detach().cpu()))
        if idx % grad_accum == 0 or idx == max_samples:
            scaler.step(opt)
            scaler.update()
            opt.zero_grad()
            steps_done += 1
        if idx == smoke_n:
            ckpts.append(_save_ckpt(model, opt, scaler, steps_done, "smoke"))
        elif idx == pilot_n:
            ckpts.append(_save_ckpt(model, opt, scaler, steps_done, "pilot"))

    ckpts.append(_save_ckpt(model, opt, scaler, steps_done, "main"))
    model.eval()
    e3_after = _eval_model(model, processor, data_root, dev_sel, max_pixels)
    improved = (e3_after["line_item_f1"] > e3_before["line_item_f1"] or e3_after["critical_em_macro"] > e3_before["critical_em_macro"]) and e3_after["unsupported_critical_count"] <= e3_before["unsupported_critical_count"]
    report = {
        "gate": "G3-MODEL-TRAIN",
        "winner_key": winner_key,
        "repo_id": repo_id,
        "load_meta": load_meta,
        "samples_seen": len(losses),
        "optimizer_steps": steps_done,
        "loss_first_10_avg": round(sum(losses[:10]) / max(1, len(losses[:10])), 4),
        "loss_last_10_avg": round(sum(losses[-10:]) / max(1, len(losses[-10:])), 4),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated(0) / (1024**3), 2),
        "checkpoints": ckpts,
        "E3_before": e3_before,
        "E3_after": e3_after,
        "promoted": bool(improved),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    out_path = OUT_DIR / "model_train_report.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out_path.read_bytes()).hexdigest()}  {out_path.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
