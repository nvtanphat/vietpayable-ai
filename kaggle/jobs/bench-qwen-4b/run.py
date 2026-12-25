"""Parallel T4 kernel: G2 screening of Qwen3-VL-4B-Instruct on stratified dev cohort."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)


def main() -> None:
    pkgs = ["bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "reportlab", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    work_src = Path("/tmp/vp_q_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    from document_ai.eval.qwen_screen import run_single_candidate_job

    run_single_candidate_job("qwen3_vl_4b", "screen_qwen3_vl_4b_report.json")


if __name__ == "__main__":
    main()
