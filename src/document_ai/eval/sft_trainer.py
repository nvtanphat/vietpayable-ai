"""Reusable G3 QLoRA NF4/FP16 SFT helpers for T4 SM 7.5 (multi-page + resume safe)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from document_ai.eval.benchmark_helpers import gold_json_target, gold_view_from_canonical
from document_ai.eval.error_analysis import evidence_support_from_text, summarize_with_taxonomy
from document_ai.layout_crops import resize_to_max_pixels
from document_ai.vlm_adapter import EXTRACTION_PROMPT, infer_qwen_vl


def _doc_source_text(dd: Path, row: dict[str, Any]) -> str:
    if row.get("channel") == "digital" and (dd / "invoice.pdf").is_file():
        from pypdf import PdfReader

        return " ".join((p.extract_text() or "") for p in PdfReader(str(dd / "invoice.pdf")).pages)
    if (dd / "annotations.json").is_file():
        ann = json.loads((dd / "annotations.json").read_text(encoding="utf-8"))
        return " ".join(str(a.get("text", "")) for a in ann.get("fields", []))
    return ""


def load_doc_views(dd: Path, pages: list[str], max_pixels: int, adaptive: bool = False) -> list[Any]:
    """Load up to 2 pages per invoice within an aggregate visual pixel budget."""
    import cv2
    import numpy as np
    from PIL import Image

    from document_ai.preprocessing import adaptive_preprocess

    raw_imgs = [Image.open(dd / pg).convert("RGB") for pg in pages[:2]]
    if adaptive:
        prepped = []
        for im in raw_imgs:
            bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
            prepped.append(Image.fromarray(cv2.cvtColor(adaptive_preprocess(bgr).image_bgr, cv2.COLOR_BGR2RGB)))
        raw_imgs = prepped
    per_cap = max(180_000, max_pixels // max(1, len(raw_imgs)))
    return [resize_to_max_pixels(im, per_cap)[0] for im in raw_imgs]


def freeze_vision_tower(model: Any) -> dict[str, Any]:
    """Explicitly freeze vision encoder / visual tower LoRA params and audit counts."""
    frozen = trainable = 0
    for name, param in model.named_parameters():
        if any(k in name.lower() for k in ("visual", "vision_tower", "vision_model")):
            param.requires_grad = False
            frozen += param.numel()
        elif param.requires_grad:
            trainable += param.numel()
    return {"vision_frozen_params": frozen, "trainable_llm_params": trainable}


def save_full_checkpoint(
    model: Any,
    opt: Any,
    scaler: Any,
    meta: dict[str, Any],
    out_dir: Path,
    stage: str,
) -> dict[str, Any]:
    """Persist adapter weights and full optimizer/scaler/RNG state with SHA-256."""
    import torch

    ckpt_dir = out_dir / "checkpoints" / stage
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(ckpt_dir / "adapter"))
    state_path = ckpt_dir / "trainer_state.pt"
    torch.save({
        **meta,
        "optimizer": opt.state_dict(),
        "scaler": scaler.state_dict(),
        "rng": torch.get_rng_state(),
        "cuda_rng": torch.cuda.get_rng_state(0),
    }, state_path)
    return {
        "stage": stage,
        "sample_idx": int(meta["sample_idx"]),
        "step": int(meta["step"]),
        "adapter_dir": str(ckpt_dir / "adapter"),
        "state_sha256": hashlib.sha256(state_path.read_bytes()).hexdigest(),
    }


def eval_e3_cohort(
    model: Any,
    processor: Any,
    data_root: Path,
    rows: list[dict[str, Any]],
    max_pixels: int,
    adaptive: bool = False,
) -> dict[str, Any]:
    """Evaluate checkpoint on stratified dev cohort with identical E3 protocol."""
    records, lats, schema_hits = [], [], 0
    for row in rows:
        dd = data_root / row["split"] / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        views = load_doc_views(dd, row["pages"], max_pixels, adaptive=adaptive)
        per_cap = max(180_000, max_pixels // max(1, len(views)))
        res = infer_qwen_vl(model, processor, views, max_pixels=per_cap, max_new_tokens=2048)
        schema_hits += int(res["schema_valid"])
        lats.append(res["latency_ms"])
        src_txt = _doc_source_text(dd, row)
        records.append({
            "document_id": row["document_id"],
            "channel": row["channel"],
            "stratum": row["stratum"],
            "gold": gold_view_from_canonical(canon),
            "pred": res["parsed"],
            "evidence_supported": evidence_support_from_text(res["parsed"], src_txt) if src_txt else {},
        })
    lats.sort()
    n = max(1, len(rows))
    return {
        "taxonomy": summarize_with_taxonomy(records),
        "schema_validity_rate": round(schema_hits / n, 4),
        "p50_latency_ms": round(lats[len(lats) // 2], 1) if lats else 0.0,
        "p95_latency_ms": round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 1) if lats else 0.0,
        "evaluated_doc_ids": [r["document_id"] for r in rows],
    }


def build_prompt_target_sft_tensors(
    processor: Any,
    views: list[Any],
    prompt: str,
    target_json: str,
    max_seq_tokens: int,
) -> tuple[dict[str, Any], Any, bool]:
    """Build assistant-only masked SFT tensors for an arbitrary (views, prompt, json) sample."""
    content = [{"type": "image", "image": im} for im in views]
    content.append({"type": "text", "text": prompt})
    prompt_text = processor.apply_chat_template([{"role": "user", "content": content}], tokenize=False, add_generation_prompt=True)
    full_text = prompt_text + target_json + (processor.tokenizer.eos_token or "")
    prompt_len = int(processor(text=[prompt_text], images=views, return_tensors="pt")["input_ids"].shape[-1])
    batch = processor(text=[full_text], images=views, return_tensors="pt")
    total_len = int(batch["input_ids"].shape[-1])
    if total_len > max_seq_tokens:
        return {}, None, True
    batch = batch.to("cuda:0")
    labels = batch["input_ids"].clone()
    labels[:, :prompt_len] = -100
    return batch, labels, False


def build_sft_tensors(
    processor: Any,
    dd: Path,
    pages: list[str],
    canon: dict[str, Any],
    max_pixels: int,
    max_seq_tokens: int,
    adaptive: bool = False,
) -> tuple[dict[str, Any], Any, bool]:
    """Build masked prompt+target SFT tensors; flag samples exceeding max_seq_tokens."""
    views = load_doc_views(dd, pages, max_pixels, adaptive=adaptive)
    return build_prompt_target_sft_tensors(processor, views, EXTRACTION_PROMPT, gold_json_target(canon), max_seq_tokens)


def should_promote(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Apply MD §4.2.7 promotion rule: quality gain without safety regression."""
    b_ov, a_ov = before["taxonomy"]["overall"], after["taxonomy"]["overall"]
    gain = a_ov["line_item_f1"] > b_ov["line_item_f1"] or a_ov["critical_em_macro"] > b_ov["critical_em_macro"]
    safe = a_ov["unsupported_critical_count"] <= b_ov["unsupported_critical_count"]
    return bool(gain and safe)


def log_progress(idx: int, total: int, loss: float, t0: float) -> None:
    print(f"[G3 {idx}/{total}] loss={loss:.4f} elapsed={time.perf_counter() - t0:.1f}s", flush=True)
