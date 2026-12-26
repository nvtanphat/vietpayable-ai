"""Phase 8 CPU audit: 36 layouts, leakage, near-dups, XML XPath eval, @page offset, Tesseract OCR."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()


def _shingle_jaccard(a: str, b: str, k: int = 5) -> float:
    sa = {a[i : i + k] for i in range(max(0, len(a) - k + 1))}
    sb = {b[i : i + k] for i in range(max(0, len(b) - k + 1))}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _audit_multipage_offsets(data_root: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Measure real pdfplumber row page vs annotations.json page (records public correction manifest)."""
    import pdfplumber

    offsets: list[dict[str, Any]] = []
    for row in rows:
        if row.get("stratum") != "multipage_invoices":
            continue
        dd = data_root / row["split"] / row["document_id"]
        if not (dd / "invoice.pdf").is_file() or not (dd / "annotations.json").is_file():
            continue
        ann = json.loads((dd / "annotations.json").read_text(encoding="utf-8"))
        ann_p1_max = max(
            (
                int(str(a["field"]).split(".")[1])
                for a in ann.get("fields", [])
                if str(a["field"]).startswith("line.") and len(str(a["field"]).split(".")) >= 3
                and a["page"] == 1 and str(a["field"]).split(".")[1].isdigit()
            ),
            default=0,
        )
        pdf_p1_rows: list[int] = []
        with pdfplumber.open(dd / "invoice.pdf") as pdf:
            if len(pdf.pages) >= 1:
                for ln in (pdf.pages[0].extract_text() or "").splitlines():
                    toks = ln.strip().split()
                    if toks and toks[0].isdigit() and 1 <= int(toks[0]) <= 60:
                        pdf_p1_rows.append(int(toks[0]))
        pdf_p1_max = max(pdf_p1_rows, default=0)
        if pdf_p1_max and ann_p1_max and pdf_p1_max != ann_p1_max:
            offsets.append({
                "document_id": row["document_id"], "split": row["split"], "layout_family": row["layout_family"],
                "ann_page1_max_row": ann_p1_max, "pdf_actual_page1_max_row": pdf_p1_max,
                "row_offset": ann_p1_max - pdf_p1_max, "cause": "css_page_margin_ignored_in_html_renderer",
            })
    return offsets


def main() -> None:
    t0 = time.perf_counter()
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "openpyxl", "pypdf", "pypdfium2", "pdfplumber", "Pillow"], check=True)
    subprocess.run(["apt-get", "update", "-qq"], check=False)
    subprocess.run(["apt-get", "install", "-y", "-qq", "tesseract-ocr", "tesseract-ocr-vie", "tesseract-ocr-eng"], check=False)

    work_src = Path("/tmp/vp_audit_src")
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    sys.path.insert(0, str(work_src / "src"))
    import os
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)

    from PIL import Image

    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, locate_source_and_dataset
    from document_ai.eval.eval_helpers import run_xml_deterministic_eval
    from document_ai.ocr_evidence import extract_ocr_tokens_from_pages

    _, data_root = locate_source_and_dataset(work_src, Path("/tmp/vp_audit_data"))
    rows = [json.loads(ln) for ln in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]

    by_split: Counter[str] = Counter()
    layouts_by_split: dict[str, set[str]] = {}
    suppliers_by_split: dict[str, set[str]] = {}
    txs_by_split: dict[str, set[str]] = {}
    xml_hashes: dict[str, list[str]] = {}
    text_sigs: list[tuple[str, str, str]] = []
    math_errors: list[str] = []
    strata_counts: Counter[str] = Counter()

    for r in rows:
        sp = str(r["split"])
        by_split[sp] += 1
        strata_counts[f"{sp}:{r['stratum']}"] += 1
        layouts_by_split.setdefault(sp, set()).add(str(r["layout_family"]))
        dd = data_root / sp / r["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        suppliers_by_split.setdefault(sp, set()).add(str(canon["seller"]["tax_id"]))
        txs_by_split.setdefault(sp, set()).add(str(canon["transaction_id"]))
        xh = hashlib.sha256((dd / "invoice.xml").read_bytes()).hexdigest()
        xml_hashes.setdefault(xh, []).append(r["document_id"])
        sig = f"{canon['seller']['name']}|{canon['invoice_number']}|{canon['total_amount']}|{'|'.join(x['sku'] for x in canon['line_items'][:5])}"
        text_sigs.append((sp, r["document_id"], sig))
        lsum = sum(Decimal(str(x["line_amount"])) for x in canon["line_items"])
        sub, tax, tot = Decimal(str(canon["subtotal_amount"])), Decimal(str(canon["total_tax_amount"])), Decimal(str(canon["total_amount"]))
        if abs(lsum - sub) > Decimal("1") or (abs(sub + tax - tot) > Decimal("1") and "AMOUNT_MISMATCH" not in canon.get("expected_exception_codes", [])):
            math_errors.append(r["document_id"])

    exact_dups = [v for v in xml_hashes.values() if len(v) > 1]
    near_dups = 0
    test_sigs = [x for x in text_sigs if x[0] == "test"][:50]
    train_sigs = [x for x in text_sigs if x[0] == "train"][:200]
    for _, _, ts in test_sigs:
        if any(_shingle_jaccard(ts, rs) >= 0.85 for _, _, rs in train_sigs):
            near_dups += 1

    sup_overlap = sorted((suppliers_by_split.get("train", set()) & suppliers_by_split.get("test", set())) | (suppliers_by_split.get("dev", set()) & suppliers_by_split.get("test", set())))
    tx_overlap = sorted((txs_by_split.get("train", set()) & txs_by_split.get("test", set())) | (txs_by_split.get("dev", set()) & txs_by_split.get("test", set())))
    heldout_overlap = sorted((layouts_by_split.get("train", set()) | layouts_by_split.get("dev", set())) & (layouts_by_split.get("test", set()) - layouts_by_split.get("train", set())))

    # Separate XML deterministic route evaluation on frozen test (200 docs) with real XPath checks.
    test_rows = [r for r in rows if r["split"] == "test"]
    xml_eval = run_xml_deterministic_eval(data_root, test_rows, lambda d: gold_view_from_canonical(json.loads((d / "canonical.json").read_text(encoding="utf-8"))))

    # Public correction manifest for @page annotation offsets (frozen test untouched!).
    offsets = _audit_multipage_offsets(data_root, rows)
    corr_p = OUT_DIR / "correction_manifest.json"
    corr_p.write_text(json.dumps({"dataset": "data-build-v5", "issue": "html_renderer_ignored_css_page_margin", "frozen_ground_truth_modified": False, "affected_doc_count": len(offsets), "entries": offsets}, indent=2), encoding="utf-8")

    # Probe Tesseract vie+eng OCR binary & latency on 4 sample scan/photo docs.
    ocr_probe = []
    for r in [x for x in rows if x["split"] == "dev" and x["channel"] in ("scan", "photo")][:4]:
        dd = data_root / "dev" / r["document_id"]
        im = Image.open(dd / r["pages"][0]).convert("RGB")
        toks, mean_c, avail, ms = extract_ocr_tokens_from_pages([im])
        ocr_probe.append({"doc": r["document_id"], "channel": r["channel"], "available": avail, "tokens": len(toks), "mean_conf": mean_c, "ms": ms})

    report: dict[str, Any] = {
        "gate": "PHASE-8-DATA-AUDIT-AND-XML-EVAL",
        "total_docs": len(rows),
        "by_split": dict(by_split),
        "unique_layouts_by_split": {k: len(v) for k, v in layouts_by_split.items()},
        "unique_layouts_total": len(set().union(*layouts_by_split.values())),
        "strata_counts": dict(sorted(strata_counts.items())),
        "exact_xml_duplicates": len(exact_dups),
        "near_duplicate_sample_test50_vs_train200": near_dups,
        "supplier_overlap_with_test": len(sup_overlap),
        "transaction_overlap_with_test": len(tx_overlap),
        "heldout_layout_leak": len(heldout_overlap),
        "unexpected_math_errors": math_errors[:20],
        "multipage_annotation_offsets_count": len(offsets),
        "xml_deterministic_test_200": xml_eval,
        "tesseract_ocr_probe": ocr_probe,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    rp = OUT_DIR / "data_audit_report.json"
    rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(
        f"{hashlib.sha256(rp.read_bytes()).hexdigest()}  {rp.name}\n"
        f"{hashlib.sha256(corr_p.read_bytes()).hexdigest()}  {corr_p.name}\n",
        encoding="utf-8",
    )
    print(json.dumps({"total": len(rows), "layouts": report["unique_layouts_total"], "sup_ov": len(sup_overlap), "tx_ov": len(tx_overlap), "offsets": len(offsets), "math_err": len(math_errors), "ocr_probe": ocr_probe}, indent=2), flush=True)


if __name__ == "__main__":
    main()
