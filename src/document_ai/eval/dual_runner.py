"""Shared dual-T4 shard launcher for leakage-free pretrained/finetuned/hybrid evaluation."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def _wait_ready_flag(flag: Path, proc: subprocess.Popen[str], timeout_s: int = 180) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if flag.is_file() or proc.poll() is not None:
            return
        time.sleep(2.0)


def install_eval_deps() -> None:
    """Install minimal eval dependencies plus Tesseract vie+eng OCR binary (no GT fallback)."""
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    subprocess.run(["apt-get", "update", "-qq"], check=False)
    subprocess.run(["apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-vie", "tesseract-ocr-eng"], check=False)


def run_dual_t4_eval(
    mode_label: str,
    split_name: str,
    shard_pair: tuple[int, int],
    shard_total: int,
    proactive_bands: int = 2,
    out_dir: Path | None = None,
) -> None:
    """Pre-fetch pinned HF weights once and execute two isolated GPU shards in parallel."""
    os.environ.setdefault("HF_HOME", "/tmp/hf_home")
    Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
    target_out = out_dir or (Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd())
    install_eval_deps()

    work_src = Path("/tmp/vp_eval_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))

    import torch
    from huggingface_hub import snapshot_download

    from document_ai.eval.benchmark_helpers import locate_source_and_dataset
    from domain.config import load_yaml

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_eval_data"))
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if (adapters and mode_label != "pretrained") else ""
    mcfg = load_yaml("configs/models.yaml")
    cand = next(c for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    snapshot_download(repo_id=str(cand["repo_id"]), revision=str(cand["pinned_revision"]))

    ad_arg = f"r'{adapter_dir}'" if adapter_dir else "None"
    worker_code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, r'{work_src / 'src'}'); "
        "from document_ai.eval.full_eval_runner import run_eval_shard; "
        f"run_eval_shard(Path(r'{data_root}'), Path(r'{target_out}'), split_name='{split_name}', "
        f"shard_idx=int(sys.argv[1]), shard_total=int(sys.argv[2]), adapter_dir={ad_arg}, "
        f"mode_label='{mode_label}', use_deskew=True, max_pixels=1048576, "
        f"proactive_bands={proactive_bands}, photo_max_pixels=1572864)"
    )
    n_gpu = torch.cuda.device_count()
    if n_gpu >= 2:
        procs: list[tuple[int, subprocess.Popen[str]]] = []
        for gpu_i, sh_i in enumerate(shard_pair):
            flag = Path(f"/tmp/vp_eval_loaded_{mode_label}_{split_name}_{sh_i}of{shard_total}.flag")
            flag.unlink(missing_ok=True)
            env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu_i), "HF_HUB_OFFLINE": "1"}
            p = subprocess.Popen([sys.executable, "-c", worker_code, str(sh_i), str(shard_total)], env=env, text=True)
            procs.append((sh_i, p))
            if gpu_i == 0:
                _wait_ready_flag(flag, p)
                if p.poll() is not None and p.returncode != 0:
                    raise RuntimeError(f"Primary shard {sh_i} failed early rc={p.returncode}")
        failed = [sh_i for sh_i, p in procs if p.wait() != 0]
        if failed:
            raise RuntimeError(f"Failed shards: {failed}")
    else:
        env = {**os.environ, "HF_HUB_OFFLINE": "1"}
        for sh_i in shard_pair:
            subprocess.run([sys.executable, "-c", worker_code, str(sh_i), str(shard_total)], env=env, check=True)

    combined = "".join(
        (target_out / f"manifest_eval_{mode_label}_{split_name}_{sh_i}of{shard_total}.sha256").read_text(encoding="utf-8")
        for sh_i in shard_pair
    )
    (target_out / "manifest.sha256").write_text(combined, encoding="utf-8")
