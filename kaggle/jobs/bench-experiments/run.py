"""G2 T4 kernel: E1 (adaptive prep), E2 (layout-aware dynamic res), and oracle diagnostics."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def main() -> None:
    t0 = time.perf_counter()
    pkgs = ["bitsandbytes", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "reportlab", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    work_src = Path("/tmp/vp_exp_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)

    from document_ai.eval.benchmark_helpers import locate_source_and_dataset, select_stratified_dev_cohort
    from document_ai.eval.qwen_screen import eval_qwen_cohort
    from domain.config import load_yaml

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_exp_data"))
    mcfg = load_yaml("configs/models.yaml")
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    winner_key = os.environ.get("WINNER_MODEL_KEY", "qwen3_vl_2b")
    for rep in sorted(Path("/kaggle/input").rglob("*_winner.json")):
        w = json.loads(rep.read_text(encoding="utf-8")).get("winner")
        if w:
            winner_key = str(w)
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == winner_key)
    cohort = select_stratified_dev_cohort(data_root, limit=24)

    baseline = eval_qwen_cohort(repo_id, data_root, cohort, max_pixels=max_pixels, adaptive=False, crops=False)
    e1_adaptive = eval_qwen_cohort(repo_id, data_root, cohort, max_pixels=max_pixels, adaptive=True, crops=False)
    e2_crops = eval_qwen_cohort(repo_id, data_root, cohort, max_pixels=max_pixels, adaptive=False, crops=True)

    report = {
        "gate": "G2-E1-E2-EXPERIMENTS",
        "winner_key": winner_key,
        "repo_id": repo_id,
        "cohort_docs": len(cohort),
        "baseline_fixed_original": baseline,
        "E1_adaptive_preprocessing": e1_adaptive,
        "E2_layout_aware_crops": e2_crops,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": round((time.perf_counter() - t0) / 3600.0, 4),
    }
    rp = OUT_DIR / "experiments_e1_e2_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
