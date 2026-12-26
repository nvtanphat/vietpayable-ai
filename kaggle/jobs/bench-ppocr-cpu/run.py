"""Parallel CPU kernel (0 GPU cost): fair G2 PP-OCRv5 screening on 40 stratified dev docs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_pp_src")
WORK_DATA = Path("/tmp/vp_pp_data")


def _worker(args: tuple[list[dict[str, Any]], str]) -> list[dict[str, Any]]:
    items, src_str = args
    os.environ["FLAGS_use_mkldnn"] = "0"  # noqa: SIM112 (PaddlePaddle reads lowercase flag)
    os.environ["FLAGS_enable_pir_api"] = "0"  # noqa: SIM112 (PaddlePaddle reads lowercase flag)
    os.environ["VIETPAYABLE_ROOT"] = src_str
    sys.path.insert(0, str(Path(src_str) / "src"))
    from paddleocr import PaddleOCR

    from document_ai.eval.error_analysis import evidence_support_from_text, parse_kv_from_ocr_text

    kw: dict[str, Any] = {"lang": "vi", "use_textline_orientation": True, "enable_mkldnn": False}
    try:
        ocr = PaddleOCR(ocr_version="PP-OCRv5", **kw)
        pin_mode = "explicit_PP-OCRv5"
    except Exception as exc:
        ocr = PaddleOCR(**kw)
        pin_mode = f"fallback_default:{type(exc).__name__}"
    out: list[dict[str, Any]] = []
    for it in items:
        t0 = time.perf_counter()
        txts: list[str] = []
        for img_path in it["imgs"][:2]:
            res = ocr.predict(img_path)
            txts.extend(str(x) for r in res for x in (r.get("rec_texts", []) if isinstance(r, dict) else []))
        lat_ms = (time.perf_counter() - t0) * 1000.0
        raw = " ".join(txts)
        pred = parse_kv_from_ocr_text(raw)
        out.append({
            "document_id": it["id"], "channel": it["channel"], "stratum": it["stratum"],
            "gold": it["gold"], "pred": pred, "evidence_supported": evidence_support_from_text(pred, raw),
            "latency_ms": lat_ms, "pin_mode": pin_mode,
        })
    return out


def main() -> None:
    t0 = time.perf_counter()
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "paddleocr", "paddlepaddle"], check=True)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)

    from document_ai.eval.benchmark_helpers import (
        gold_view_from_canonical,
        locate_source_and_dataset,
        select_stratified_dev_cohort,
    )
    from document_ai.eval.error_analysis import summarize_with_taxonomy

    _, data_root = locate_source_and_dataset(WORK_SRC, WORK_DATA)
    cohort = select_stratified_dev_cohort(data_root, limit=40)
    payload = [
        {
            "id": r["document_id"], "channel": r["channel"], "stratum": r["stratum"],
            "imgs": [str(data_root / "dev" / r["document_id"] / pg) for pg in r["pages"][:2]],
            "gold": gold_view_from_canonical(json.loads((data_root / "dev" / r["document_id"] / "canonical.json").read_text(encoding="utf-8"))),
        }
        for r in cohort
    ]
    # Run 2 CPU processes in parallel across the 4-core Kaggle CPU container.
    shards = [payload[0::2], payload[1::2]]
    with ProcessPoolExecutor(max_workers=2) as ex:
        parts = list(ex.map(_worker, [(s, str(WORK_SRC)) for s in shards]))
    recs = [r for p in parts for r in p]
    lats = sorted(float(r.pop("latency_ms")) for r in recs)
    pin_modes = sorted({str(r.pop("pin_mode")) for r in recs})
    resolved = sorted(str(p.name) for p in (Path.home() / ".paddlex").rglob("*") if p.is_dir() and ("OCR" in p.name or "PP-" in p.name))
    try:
        from paddleocr import PPStructureV3  # noqa: F401
        st_v3 = "available"
    except Exception as exc:
        st_v3 = f"unavailable:{type(exc).__name__}"
    n = max(1, len(lats))
    report = {
        "gate": "G2-PPOCRV5-CPU-40DEV",
        "pin_modes": pin_modes,
        "pp_structure_v3": st_v3,
        "resolved_models": resolved[:20],
        "dev_docs_evaluated": len(recs),
        "evaluated_doc_ids": [r["document_id"] for r in recs],
        "taxonomy": summarize_with_taxonomy(recs),
        "p50_latency_ms": round(lats[n // 2], 1) if lats else 0.0,
        "p95_latency_ms": round(lats[min(n - 1, int(n * 0.95))], 1) if lats else 0.0,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "elapsed_gpu_hours": 0.0,
    }
    rp = OUT_DIR / "ppocr_v5_cpu_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
