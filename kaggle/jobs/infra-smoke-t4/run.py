"""G0 T4 GPU infrastructure feasibility probe executed on Kaggle."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

# Set HF cache before importing torch/transformers per architecture §4.2.
os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def probe_gpu_and_env() -> dict[str, Any]:
    import torch

    devices = []
    for idx in range(torch.cuda.device_count()):
        props = torch.cuda.get_device_properties(idx)
        devices.append({
            "index": idx,
            "name": props.name,
            "compute_capability": [props.major, props.minor],
            "total_vram_gb": round(props.total_memory / (1024**3), 2),
            "is_t4_sm75": props.major == 7 and props.minor == 5,
        })
    return {
        "torch": torch.__version__,
        "cuda_version": torch.version.cuda,
        "cuda_available": torch.cuda.is_available(),
        "device_count": torch.cuda.device_count(),
        "devices": devices,
        "hf_home": os.environ["HF_HOME"],
        "hf_home_free_gb": round(shutil.disk_usage(os.environ["HF_HOME"]).free / (1024**3), 2),
        "working_free_gb": round(shutil.disk_usage(OUT_DIR).free / (1024**3), 2),
    }


def probe_fp16_and_sdpa() -> dict[str, Any]:
    import torch
    import torch.nn.functional as F

    if not torch.cuda.is_available():
        return {"status": "BLOCKED", "reason": "CUDA unavailable"}
    device = torch.device("cuda:0")
    t0 = time.perf_counter()
    a = torch.randn((1024, 1024), device=device, dtype=torch.float16)
    b = torch.randn((1024, 1024), device=device, dtype=torch.float16)
    with torch.amp.autocast("cuda", dtype=torch.float16):
        c = a @ b
        q = torch.randn((2, 4, 64, 64), device=device, dtype=torch.float16)
        attn = F.scaled_dot_product_attention(q, q, q)
    torch.cuda.synchronize()
    finite = bool(torch.isfinite(c).all() and torch.isfinite(attn).all())
    return {
        "status": "PASS" if finite else "FAIL",
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        "peak_vram_mb": round(torch.cuda.max_memory_allocated(0) / (1024**2), 2),
        "bf16_supported": bool(torch.cuda.is_bf16_supported()),
    }


def probe_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for pkg in ("transformers", "peft", "bitsandbytes", "accelerate", "datasets", "paddleocr", "PIL", "cv2", "pypdfium2", "pdfplumber"):
        try:
            mod = __import__(pkg)
            versions[pkg] = str(getattr(mod, "__version__", "installed"))
        except Exception as exc:
            versions[pkg] = f"missing ({type(exc).__name__})"
    return versions


def probe_qlora_nf4_resume() -> dict[str, Any]:
    """Smoke-test NF4 4-bit forward/backward + LoRA-style adapter save/resume on T4."""
    import subprocess
    import sys

    import torch

    if not torch.cuda.is_available():
        return {"status": "BLOCKED", "reason": "CUDA unavailable"}
    try:
        import bitsandbytes as bnb
    except ImportError:
        install = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "bitsandbytes"],
            capture_output=True, text=True, timeout=240,
        )
        if install.returncode != 0:
            return {"status": "BLOCKED", "reason": f"bitsandbytes install failed: {install.stderr[-600:]}"}
        import bitsandbytes as bnb

    torch.manual_seed(20261225)
    base = bnb.nn.Linear4bit(
        256, 256, bias=False, compute_dtype=torch.float16, compress_statistics=True, quant_type="nf4"
    ).to("cuda:0")
    lora_a = torch.nn.Parameter(torch.randn(16, 256, device="cuda:0", dtype=torch.float32) * 0.02)
    lora_b = torch.nn.Parameter(torch.zeros(256, 16, device="cuda:0", dtype=torch.float32))
    opt = torch.optim.AdamW([lora_a, lora_b], lr=5e-5)
    scaler = torch.amp.GradScaler("cuda")
    losses: list[float] = []
    for _ in range(3):
        x = torch.randn(2, 256, device="cuda:0", dtype=torch.float16)
        with torch.amp.autocast("cuda", dtype=torch.float16):
            y = base(x) + (x.float() @ lora_a.t() @ lora_b.t()).to(torch.float16)
            loss = (y.float() ** 2).mean()
        opt.zero_grad()
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        losses.append(float(loss.detach().cpu()))

    ckpt = Path(tempfile.gettempdir()) / "qlora_smoke.pt"
    torch.save({
        "lora_a": lora_a.detach().cpu(),
        "lora_b": lora_b.detach().cpu(),
        "opt": opt.state_dict(),
        "scaler": scaler.state_dict(),
        "rng": torch.get_rng_state(),
        "cuda_rng": torch.cuda.get_rng_state(0),
    }, ckpt)
    state = torch.load(ckpt, map_location="cpu", weights_only=False)
    diff = float((lora_a.detach().cpu() - state["lora_a"]).abs().max())
    ckpt_sha = hashlib.sha256(ckpt.read_bytes()).hexdigest()
    ckpt.unlink(missing_ok=True)
    ok = all(torch.isfinite(torch.tensor(losses))) and diff == 0.0
    return {
        "status": "PASS" if ok else "FAIL",
        "bitsandbytes_version": str(getattr(bnb, "__version__", "unknown")),
        "losses": [round(v, 6) for v in losses],
        "resume_max_abs_diff": diff,
        "checkpoint_sha256": ckpt_sha,
        "peak_vram_mb": round(torch.cuda.max_memory_allocated(0) / (1024**2), 2),
    }


def main() -> None:
    t0 = time.perf_counter()
    report = {
        "gate": "G0-T4",
        "gpu": probe_gpu_and_env(),
        "fp16_sdpa": probe_fp16_and_sdpa(),
        "versions": probe_versions(),
        "qlora_nf4_resume": probe_qlora_nf4_resume(),
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    out = OUT_DIR / "infra_t4_report.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (OUT_DIR / "manifest.sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
