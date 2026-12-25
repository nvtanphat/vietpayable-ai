"""Phase E dual-T4 runner: launch shards 2 & 3 of 4 on frozen test (200 docs across 2 kernels)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
SPLIT = "test"
SHARD_PAIR = (2, 3)
SHARD_TOTAL = 4


def _wait_ready_flag(flag: Path, proc: subprocess.Popen[str], timeout_s: int = 180) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if flag.is_file() or proc.poll() is not None:
            return
        time.sleep(2.0)


def _run_shards(work_src: Path, data_root: Path, adapter_dir: str, n_gpu: int) -> None:
    worker_code = (
        "import sys; from pathlib import Path; "
        f"sys.path.insert(0, r'{work_src / 'src'}'); "
        "from document_ai.eval.full_eval_runner import run_eval_shard; "
        f"run_eval_shard(Path(r'{data_root}'), Path(r'{OUT_DIR}'), split_name='{SPLIT}', "
        "shard_idx=int(sys.argv[1]), shard_total=int(sys.argv[2]), "
        f"adapter_dir=r'{adapter_dir}', use_deskew=True, max_pixels=1048576, proactive_bands=2, photo_max_pixels=1572864)"
    )
    if n_gpu >= 2:
        procs: list[tuple[int, subprocess.Popen[str]]] = []
        for gpu_i, sh_i in enumerate(SHARD_PAIR):
            flag = Path(f"/tmp/vp_eval_loaded_{SPLIT}_{sh_i}of{SHARD_TOTAL}.flag")
            flag.unlink(missing_ok=True)
            env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu_i), "HF_HUB_OFFLINE": "1"}
            p = subprocess.Popen([sys.executable, "-c", worker_code, str(sh_i), str(SHARD_TOTAL)], env=env, text=True)
            procs.append((sh_i, p))
            if gpu_i == 0:
                _wait_ready_flag(flag, p)
                if p.poll() is not None and p.returncode != 0:
                    raise RuntimeError(f"Primary shard {sh_i} exited early rc={p.returncode}")
        failed = [sh_i for sh_i, p in procs if p.wait() != 0]
        if failed:
            raise RuntimeError(f"Failed shards: {failed}")
    else:
        env = {**os.environ, "HF_HUB_OFFLINE": "1"}
        for sh_i in SHARD_PAIR:
            subprocess.run([sys.executable, "-c", worker_code, str(sh_i), str(SHARD_TOTAL)], env=env, check=True)
    combined = "".join((OUT_DIR / f"manifest_{SPLIT}_{sh_i}of{SHARD_TOTAL}.sha256").read_text(encoding="utf-8") for sh_i in SHARD_PAIR)
    (OUT_DIR / "manifest.sha256").write_text(combined, encoding="utf-8")


def main() -> None:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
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
    adapter_dir = str(sorted(Path("/kaggle/input").rglob("adapter_config.json"))[0].parent)
    mcfg = load_yaml("configs/models.yaml")
    cand = next(c for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    # Pre-fetch weights once so both GPU workers load from local cache with zero race.
    snapshot_download(repo_id=str(cand["repo_id"]), revision=str(cand["pinned_revision"]))
    _run_shards(work_src, data_root, adapter_dir, torch.cuda.device_count())


if __name__ == "__main__":
    main()
