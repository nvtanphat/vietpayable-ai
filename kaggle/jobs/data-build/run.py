"""G1 Kaggle CPU job: parallel HTML/CSS/SVG build of 2,300 synthetic VAT invoices + validation."""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import random
import shutil
import subprocess
import sys
import time
import zipfile
from collections import Counter
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_ROOT = Path("/tmp/vp_src")


def _install_deps() -> None:
    pkgs = ["playwright", "reportlab", "pypdf", "pypdfium2", "pdfplumber", "defusedxml", "PyYAML", "pydantic", "pydantic-settings", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    if shutil.which("apt-get") and not Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").is_file():
        subprocess.run(["apt-get", "update", "-qq"], check=True)
        subprocess.run(["apt-get", "install", "-y", "-qq", "fonts-dejavu-core", "fonts-liberation"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install-deps", "chromium"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)


def _unpack_source() -> Path:
    if WORK_ROOT.exists():
        shutil.rmtree(WORK_ROOT)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if manifests and (manifests[0].parent / "vietpayable_src").is_dir():
        shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_ROOT)
    else:
        found = sorted(Path("/kaggle/input").rglob("vietpayable_src.zip"))
        if not found:
            raise FileNotFoundError("Missing vietpayable_src/ or vietpayable_src.zip in /kaggle/input")
        WORK_ROOT.mkdir(parents=True)
        with zipfile.ZipFile(found[0], "r") as zf:
            zf.extractall(WORK_ROOT)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_ROOT)
    sys.path.insert(0, str(WORK_ROOT / "src"))
    return WORK_ROOT


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _render_chunk(args: tuple[list[tuple[int, dict[str, Any]]], str, dict[str, Any], int]) -> dict[str, Any]:
    """Worker process: keep one Playwright Chromium instance alive for an invoice shard."""
    chunk, out_root_str, render_cfg, base_seed = args
    sys.path.insert(0, str(WORK_ROOT / "src"))
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_ROOT)

    from data_engine.acquisition import apply_acquisition
    from data_engine.html_renderer import HtmlInvoiceRenderer
    from data_engine.renderer import render_invoice_xml
    from data_engine.validator import check_annotations, check_record_arithmetic, check_xml_and_pdf, file_sha256

    out_root = Path(out_root_str)
    errors: list[str] = []
    rows: list[dict[str, Any]] = []
    total_pages = 0
    total_images = 0

    with HtmlInvoiceRenderer() as renderer:
        for idx, rec in chunk:
            rng = random.Random(base_seed + 505 + idx)
            doc_dir = out_root / rec["split"] / rec["document_id"]
            doc_dir.mkdir(parents=True, exist_ok=True)
            xml_bytes = render_invoice_xml(rec, str(render_cfg["xml_namespace"]))
            pdf_bytes, png_pages, anns = renderer.render(
                rec, int(render_cfg["digital_dpi"]), str(render_cfg["synthetic_watermark"])
            )
            xml_path = doc_dir / "invoice.xml"
            pdf_path = doc_dir / "invoice.pdf"
            xml_path.write_bytes(xml_bytes)
            pdf_path.write_bytes(pdf_bytes)

            page_dims: dict[int, tuple[int, int]] = {}
            page_files: list[str] = []
            transforms: list[dict[str, Any]] = []
            doc_anns = anns
            for pi, pb in enumerate(png_pages, start=1):
                page_anns = [a for a in doc_anns if int(a["page"]) == pi]
                deg_bytes, deg_anns, tmeta = apply_acquisition(pb, rec["channel"], page_anns, render_cfg, rng)
                img_name = f"page_{pi:02d}.png"
                (doc_dir / img_name).write_bytes(deg_bytes)
                with Image.open(BytesIO(deg_bytes)) as im:
                    page_dims[pi] = im.size
                doc_anns = [a for a in doc_anns if int(a["page"]) != pi] + deg_anns
                transforms.append({"page": pi, **tmeta})
                page_files.append(img_name)
                total_images += 1
            total_pages += len(png_pages)

            (doc_dir / "annotations.json").write_text(
                json.dumps({"document_id": rec["document_id"], "page_dims": page_dims, "transforms": transforms, "fields": doc_anns}, ensure_ascii=False),
                encoding="utf-8",
            )
            (doc_dir / "canonical.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")

            errors.extend(check_record_arithmetic(rec))
            errors.extend(check_xml_and_pdf(rec, xml_path, pdf_path))
            errors.extend(check_annotations(rec, doc_anns, page_dims))
            rows.append({
                "document_id": rec["document_id"],
                "split": rec["split"],
                "dev_subset": rec.get("dev_subset"),
                "test_cohort": rec.get("test_cohort"),
                "stratum": rec["stratum"],
                "channel": rec["channel"],
                "layout_family": rec["layout_family"],
                "supplier_id": rec["supplier_id"],
                "transaction_id": rec["transaction_id"],
                "pages": page_files,
                "xml_sha256": _sha256_bytes(xml_bytes),
                "pdf_sha256": _sha256_bytes(pdf_bytes),
                "canonical_sha256": file_sha256(doc_dir / "canonical.json"),
            })
    return {"errors": errors, "rows": rows, "total_pages": total_pages, "total_images": total_images}


def _write_dataset(out_root: Path) -> dict[str, Any]:
    from data_engine.invoice_builder import build_invoice_corpus
    from data_engine.procurement import build_procurement_ledger
    from data_engine.validator import check_split_leakage, file_sha256
    from domain.config import load_yaml

    t0 = time.perf_counter()
    cfg = load_yaml("configs/data_generation.yaml")
    render_cfg = cfg["rendering"]
    ledger = build_procurement_ledger()
    corpus = build_invoice_corpus(ledger)

    if out_root.exists():
        shutil.rmtree(out_root)
    for sp in ("train", "dev", "test"):
        (out_root / sp).mkdir(parents=True, exist_ok=True)
    (out_root / "ledger.json").write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")

    n_workers = max(1, min(4, os.cpu_count() or 2))
    indexed = list(enumerate(corpus))
    shards = [indexed[i::n_workers] for i in range(n_workers)]
    payloads = [(sh, str(out_root), render_cfg, int(cfg["seed"])) for sh in shards if sh]
    print(f"Rendering {len(corpus)} HTML/CSS invoices across {len(payloads)} Chromium workers...", flush=True)

    ctx = mp.get_context("spawn")
    with ctx.Pool(processes=len(payloads)) as pool:
        results = pool.map(_render_chunk, payloads)

    errors: list[str] = []
    manifest_rows: list[dict[str, Any]] = []
    total_pages = total_images = 0
    for res in results:
        errors.extend(res["errors"])
        manifest_rows.extend(res["rows"])
        total_pages += int(res["total_pages"])
        total_images += int(res["total_images"])
    manifest_rows.sort(key=lambda r: r["document_id"])

    strata_counts = Counter(f"{r['split']}:{r['stratum']}" for r in manifest_rows)
    channel_counts = Counter(f"{r['split']}:{r['channel']}" for r in manifest_rows)
    family_counts = Counter(r["layout_family"] for r in manifest_rows)
    leakage = check_split_leakage(corpus)
    (out_root / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in manifest_rows) + "\n", encoding="utf-8"
    )
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "gate": "G1-DATA-BUILD-HTML",
        "renderer": "playwright-chromium-html-css-svg",
        "workers": len(payloads),
        "track": cfg["track"],
        "seed": cfg["seed"],
        "suppliers": len(ledger["suppliers"]),
        "skus": len(ledger["skus"]),
        "transactions": len(ledger["transactions"]),
        "originals_total": len(corpus),
        "split_counts": {sp: sum(1 for r in corpus if r["split"] == sp) for sp in ("train", "dev", "test")},
        "total_pages": total_pages,
        "total_images": total_images,
        "docs_per_sec": round(len(corpus) / max(0.01, elapsed), 2),
        "elapsed_seconds": elapsed,
        "unique_layout_families": len(family_counts),
        "strata_counts": dict(sorted(strata_counts.items())),
        "channel_counts": dict(sorted(channel_counts.items())),
        "leakage": leakage,
        "validator_error_count": len(errors),
        "validator_errors_sample": errors[:25],
        "manifest_sha256": file_sha256(out_root / "manifest.jsonl"),
        "ledger_sha256": file_sha256(out_root / "ledger.json"),
        "status": "PASS" if (len(errors) == 0 and leakage["leak_free"] and len(family_counts) == 36 and total_pages > len(corpus)) else "FAIL",
    }


def main() -> None:
    _install_deps()
    _unpack_source()
    dataset_dir = OUT_DIR / "synthetic_vat_dataset"
    report = _write_dataset(dataset_dir)
    archive_path = OUT_DIR / "synthetic_vat_dataset.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for fp in sorted(dataset_dir.rglob("*")):
            if fp.is_file():
                zf.write(fp, fp.relative_to(dataset_dir).as_posix())
    shutil.rmtree(dataset_dir)
    report["archive_sha256"] = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    report["archive_size_mb"] = round(archive_path.stat().st_size / (1024**2), 2)
    report_path = OUT_DIR / "data_build_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    digest = hashlib.sha256(report_path.read_bytes()).hexdigest()
    (OUT_DIR / "manifest.sha256").write_text(f"{digest}  {report_path.name}\n{report['archive_sha256']}  {archive_path.name}\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["status"] != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
