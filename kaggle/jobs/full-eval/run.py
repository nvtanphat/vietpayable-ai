"""Dual-T4 leakage-free evaluation launcher: fine-tuned + hybrid, frozen test shards 0 & 1 of 4."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path


def main() -> None:
    work_src = Path("/tmp/vp_eval_boot")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.dual_runner import run_dual_t4_eval

    run_dual_t4_eval(mode_label="finetuned", split_name="test", shard_pair=(0, 1), shard_total=4)


if __name__ == "__main__":
    main()
