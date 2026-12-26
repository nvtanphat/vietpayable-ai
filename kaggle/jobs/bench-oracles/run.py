"""Parallel CPU kernel: full 100-doc dev oracle benchmark (XML, digital PDF, G4 calibration, G6 latency)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_ora_src")
WORK_DATA = Path("/tmp/vp_ora_data")


def _bootstrap() -> Path:
    pkgs = ["PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "pypdfium2", "pdfplumber", "openpyxl"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))
    if WORK_DATA.exists():
        shutil.rmtree(WORK_DATA)
    WORK_DATA.mkdir(parents=True)
    zips = sorted(Path("/kaggle/input").rglob("synthetic_vat_dataset.zip"))
    if zips:
        with zipfile.ZipFile(zips[0], "r") as zf:
            names = set(zf.namelist())
            zf.extract("manifest.jsonl", WORK_DATA)
            for line in (WORK_DATA / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                if r.get("split") == "dev":
                    for fn in ("canonical.json", "invoice.xml", "invoice.pdf"):
                        nm = f"dev/{r['document_id']}/{fn}"
                        if nm in names:
                            zf.extract(nm, WORK_DATA)
        return WORK_DATA
    return sorted(Path("/kaggle/input").rglob("manifest.jsonl"))[0].parent


def _doc_to_pred(doc: Any) -> dict[str, Any]:
    return {
        "invoice_number": doc.invoice_number.normalized,
        "invoice_date": doc.invoice_date.normalized,
        "seller_tax_id": doc.seller_tax_id.normalized,
        "subtotal_amount": doc.subtotal_amount.normalized,
        "total_tax_amount": doc.total_tax_amount.normalized,
        "total_amount": doc.total_amount.normalized,
        "line_items": [{"sku": ln.sku.normalized, "quantity": ln.quantity.normalized, "line_amount": ln.line_amount.normalized} for ln in doc.line_items],
    }


def main() -> None:
    t0 = time.perf_counter()
    data_root = _bootstrap()
    from document_ai.calibration import ReliabilitySignals, compute_brier_and_ece, evaluate_abstention
    from document_ai.eval.benchmark_helpers import gold_view_from_canonical, load_split_rows
    from document_ai.eval.runtime_profile import measure_latency_ms
    from document_ai.metrics import binomial_upper_bound, evaluate_predictions
    from document_ai.pdf_extractor import extract_from_digital_pdf
    from domain.financial import verify_invoice_arithmetic
    from domain.xml_parser import parse_invoice_xml

    dev_rows = load_split_rows(data_root, "dev")
    xml_recs, pdf_recs = [], []
    probs, labels = [], []
    sample_pdf: bytes | None = None
    for row in dev_rows:
        dd = data_root / "dev" / row["document_id"]
        canon = json.loads((dd / "canonical.json").read_text(encoding="utf-8"))
        gold = gold_view_from_canonical(canon)
        xdoc = parse_invoice_xml((dd / "invoice.xml").read_bytes(), row["document_id"])
        xml_recs.append({"gold": gold, "pred": _doc_to_pred(xdoc)})
        if row["channel"] == "digital":
            pdf_bytes = (dd / "invoice.pdf").read_bytes()
            if sample_pdf is None:
                sample_pdf = pdf_bytes
            pdoc, ir = extract_from_digital_pdf(pdf_bytes, row["document_id"])
            pred = _doc_to_pred(pdoc)
            pdf_recs.append({"gold": gold, "pred": pred})
            if row.get("dev_subset") == "calibration":
                fin = verify_invoice_arithmetic(pdoc)
                ev = evaluate_predictions([{"gold": gold, "pred": pred}])
                correct = int(ev["all_critical_fields_doc_em"] == 1.0)
                dec = evaluate_abstention(ReliabilitySignals(
                    ocr_confidence=1.0 if ir.pdf_text_trusted else None,
                    evidence_match_ratio=1.0 if ir.pdf_text_trusted else 0.0,
                    schema_completeness=1.0 if fin.valid else 0.5,
                    arithmetic_valid=fin.valid,
                    schema_valid=True,
                    line_items_valid=bool(pdoc.line_items),
                    all_critical_present=bool(pdoc.invoice_number.normalized and pdoc.total_amount.normalized),
                    duplicate_detected=False,
                    po_match_ok=True,
                    supported_xml_or_trusted_pdf=ir.pdf_text_trusted,
                    has_blocking_exception=bool(canon.get("expected_exception_codes")),
                    unsupported_critical_count=0 if fin.valid else 1,
                ))
                probs.append(dec.reliability_score)
                labels.append(correct)

    false_accepts = sum(1 for p, y in zip(probs, labels, strict=True) if p >= 0.95 and y == 0)
    report = {
        "gate": "G2-G4-G6-ORACLES-CPU",
        "dev_docs_total": len(dev_rows),
        "xml_dev_metrics": evaluate_predictions(xml_recs),
        "digital_pdf_dev_metrics": evaluate_predictions(pdf_recs),
        "digital_pdf_latency_ms": measure_latency_ms(lambda: extract_from_digital_pdf(sample_pdf or b"", "lat"), warmup=2, repeats=10) if sample_pdf else {},
        "dev_calibration": {
            "digital_docs": len(probs),
            "metrics": compute_brier_and_ece(probs, labels, bins=10) if probs else {},
            "false_accepts": false_accepts,
            "upper_95_bound": binomial_upper_bound(false_accepts, len(probs), confidence=0.95) if probs else 1.0,
        },
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    out = OUT_DIR / "oracles_cpu_report.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
