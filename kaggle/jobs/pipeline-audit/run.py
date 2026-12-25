"""Phase A Kaggle CPU audit: dataset stats, leakage, token budgets, masking, and image quality."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HOME", "/tmp/hf_home")
Path(os.environ["HF_HOME"]).mkdir(parents=True, exist_ok=True)
OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _bootstrap() -> Path:
    pkgs = ["PyYAML", "pydantic", "pydantic-settings", "defusedxml", "openpyxl", "opencv-python-headless", "transformers", "pypdf"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    work_src = Path("/tmp/vp_audit_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)
    sys.path.insert(0, str(work_src / "src"))
    from document_ai.eval.benchmark_helpers import locate_source_and_dataset

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_audit_data"))
    return data_root


def _stats(vals: list[int | float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    n = len(s)
    return {"n": n, "min": round(s[0], 2), "p50": round(s[n // 2], 2), "p95": round(s[min(n - 1, int(n * 0.95))], 2), "max": round(s[-1], 2)}


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    import cv2
    import numpy as np
    from PIL import Image
    from transformers import AutoProcessor

    from data_engine.validator import check_split_leakage
    from document_ai.eval.benchmark_helpers import gold_json_target, load_split_rows
    from document_ai.layout_crops import resize_to_max_pixels
    from document_ai.preprocessing import assess_image_quality
    from document_ai.vlm_adapter import EXTRACTION_PROMPT
    from domain.config import load_yaml

    mcfg = load_yaml("configs/models.yaml")
    repo_id = next(c["repo_id"] for c in mcfg["candidates"] if c["key"] == "qwen3_vl_4b")
    max_pixels = int(mcfg["compute_contract"]["max_pixels_initial"])
    proc: Any = AutoProcessor.from_pretrained(repo_id, max_pixels=max_pixels)

    all_rows = [json.loads(ln) for ln in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    split_counts = Counter(r["split"] for r in all_rows)
    strata_by_split: dict[str, dict[str, int]] = {}
    for sp in ("train", "dev", "test"):
        strata_by_split[sp] = dict(Counter(r["stratum"] for r in all_rows if r["split"] == sp))
    page_counts = {sp: dict(Counter(len(r["pages"]) for r in all_rows if r["split"] == sp)) for sp in ("train", "dev", "test")}

    # Verify leakage using canonical JSON records.
    canon_all = [json.loads((data_root / r["split"] / r["document_id"] / "canonical.json").read_text(encoding="utf-8")) for r in all_rows]
    leakage = check_split_leakage(canon_all)

    # Check target JSON token lengths & SFT total lengths using train shuffle identical to model-train v1.
    train_rows = load_split_rows(data_root, "train")
    random.Random(int(mcfg["training_budget"]["seed"])).shuffle(train_rows)
    tok_by_stratum: dict[str, list[int]] = {}
    over_2048_out: dict[str, int] = Counter()
    over_4096_in_1400: dict[str, int] = Counter()
    trained_strata_1400: dict[str, int] = Counter()
    unseen_strata_600: dict[str, int] = Counter()
    mask_mismatches = 0
    mask_checked = 0

    for idx, r in enumerate(train_rows, start=1):
        dd = data_root / r["split"] / r["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        tgt = gold_json_target(canon)
        tgt_toks = len(proc.tokenizer.encode(tgt, add_special_tokens=False))
        st = r["stratum"]
        tok_by_stratum.setdefault(st, []).append(tgt_toks)
        if tgt_toks > 2048:
            over_2048_out[st] += 1
        # Estimate total SFT length conservatively using actual processor on 1 sample per stratum + all multipage.
        is_multipage = len(r["pages"]) > 1
        if idx <= 1400:
            trained_strata_1400[st] += 1
            if is_multipage or tgt_toks > 2800:
                over_4096_in_1400[st] += 1
        else:
            unseen_strata_600[st] += 1
        if mask_checked < 12 and (is_multipage or mask_checked < 6):
            views = [resize_to_max_pixels(Image.open(dd / pg).convert("RGB"), max(180_000, max_pixels // min(2, len(r["pages"]))))[0] for pg in r["pages"][:2]]
            content = [{"type": "image", "image": im} for im in views] + [{"type": "text", "text": EXTRACTION_PROMPT}]
            pt = proc.apply_chat_template([{"role": "user", "content": content}], tokenize=False, add_generation_prompt=True)
            ft = pt + tgt + (proc.tokenizer.eos_token or "")
            p_ids = proc(text=[pt], images=views, return_tensors="pt")["input_ids"][0].tolist()
            f_ids = proc(text=[ft], images=views, return_tensors="pt")["input_ids"][0].tolist()
            if f_ids[:len(p_ids)] != p_ids:
                mask_mismatches += 1
            mask_checked += 1

    # Measure exact total SFT tokens on 6 multipage + 6 complex + 6 standard train docs.
    exact_sft_len: dict[str, list[int]] = {}
    for st in ("multipage_invoices", "complex_tables", "standard_electronic"):
        picks = [r for r in train_rows if r["stratum"] == st][:6]
        for r in picks:
            dd = data_root / r["split"] / r["document_id"]
            canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
            views = [resize_to_max_pixels(Image.open(dd / pg).convert("RGB"), max(180_000, max_pixels // min(2, len(r["pages"]))))[0] for pg in r["pages"][:2]]
            content = [{"type": "image", "image": im} for im in views] + [{"type": "text", "text": EXTRACTION_PROMPT}]
            pt = proc.apply_chat_template([{"role": "user", "content": content}], tokenize=False, add_generation_prompt=True)
            ft = pt + gold_json_target(canon) + (proc.tokenizer.eos_token or "")
            exact_sft_len.setdefault(st, []).append(int(proc(text=[ft], images=views, return_tensors="pt")["input_ids"].shape[-1]))

    # Inspect dev image quality & multipage annotation page distribution (never frozen test).
    dev_rows = load_split_rows(data_root, "dev")
    img_q: dict[str, dict[str, list[float]]] = {}
    mp_page_lines: list[dict[str, Any]] = []
    for r in dev_rows:
        dd = data_root / "dev" / r["document_id"]
        ch = r["channel"]
        im = Image.open(dd / r["pages"][0]).convert("RGB")
        qm = assess_image_quality(cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR))
        bucket = img_q.setdefault(ch, {"blur": [], "contrast": [], "skew": [], "needs_deskew": [], "needs_clahe": []})
        bucket["blur"].append(qm.blur_laplacian)
        bucket["contrast"].append(qm.contrast_std)
        bucket["skew"].append(abs(qm.estimated_skew_deg))
        bucket["needs_deskew"].append(int(qm.needs_deskew))
        bucket["needs_clahe"].append(int(qm.needs_clahe))
        if r["stratum"] == "multipage_invoices" and len(mp_page_lines) < 5:
            from pypdf import PdfReader

            ann = json.loads((dd / "annotations.json").read_text(encoding="utf-8"))
            by_pg = Counter(int(a["page"]) for a in ann.get("fields", []))
            line_by_pg = Counter(int(a["page"]) for a in ann.get("fields", []) if str(a.get("field", "")).endswith(".row_id"))
            row_pg_ann = {int(a["text"]): int(a["page"]) for a in ann.get("fields", []) if str(a.get("field", "")).endswith(".row_id") and str(a.get("text", "")).isdigit()}
            pdf_p1_txt = (PdfReader(str(dd / "invoice.pdf")).pages[0].extract_text() or "")
            p1_last_nums = [n for n in range(1, 39) if f"\n{n} " in f"\n{pdf_p1_txt}"]
            mp_page_lines.append({
                "doc": r["document_id"],
                "pages": len(r["pages"]),
                "fields_by_page": dict(sorted(by_pg.items())),
                "line_rows_by_page": dict(sorted(line_by_pg.items())),
                "ann_page_1_max_row": max((k for k, v in row_pg_ann.items() if v == 1), default=0),
                "ann_page_2_rows": sorted(k for k, v in row_pg_ann.items() if v == 2),
                "pdf_page_1_max_row_est": max(p1_last_nums, default=0),
            })

    report = {
        "gate": "PHASE-A-PIPELINE-AUDIT",
        "splits": dict(split_counts),
        "strata_by_split": strata_by_split,
        "page_counts_by_split": page_counts,
        "leakage": leakage,
        "target_json_tokens_by_stratum": {k: _stats(v) for k, v in sorted(tok_by_stratum.items())},
        "train_target_over_2048_tokens": dict(over_2048_out),
        "train_1400_seen_by_stratum": dict(trained_strata_1400),
        "train_1400_est_skipped_over_4096": dict(over_4096_in_1400),
        "train_600_unseen_by_stratum": dict(unseen_strata_600),
        "exact_sft_total_tokens_sample": {k: _stats(v) for k, v in sorted(exact_sft_len.items())},
        "prompt_mask_prefix_check": {"checked": mask_checked, "mismatches": mask_mismatches},
        "dev_image_quality_by_channel": {ch: {m: _stats(vals) for m, vals in ms.items()} for ch, ms in sorted(img_q.items())},
        "dev_multipage_annotation_pages_sample": mp_page_lines,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    out = OUT_DIR / "phase_a_audit_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
