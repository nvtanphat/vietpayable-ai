"""Phase E Kaggle T4 shard 1/2 entrypoint (dev 100 first, then frozen test 200)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def main() -> None:
    pkgs = ["peft", "bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
    work_src = Path("/tmp/vp_eval_src")
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    import shutil

    if work_src.exists():
        shutil.rmtree(work_src)
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset
    from document_ai.eval.full_eval_runner import run_eval_shard

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_eval_data"))
    adapters = sorted(Path("/kaggle/input").rglob("adapter_config.json"))
    adapter_dir = str(adapters[0].parent) if adapters else None
    run_eval_shard(data_root, OUT_DIR, split_name="dev", shard_idx=1, shard_total=2, adapter_dir=adapter_dir)


if __name__ == "__main__":
    main()
