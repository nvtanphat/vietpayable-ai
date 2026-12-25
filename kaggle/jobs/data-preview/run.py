"""Quick Kaggle CPU job: render 6 upgraded HTML/CSS Vietnamese VAT invoice previews."""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

OUT_DIR = Path("/kaggle/working") if Path("/kaggle/working").is_dir() else Path.cwd()
WORK_SRC = Path("/tmp/vp_prev_src")


def main() -> None:
    pkgs = ["playwright", "pypdfium2", "PyYAML", "pydantic", "pydantic-settings", "defusedxml", "pypdf", "openpyxl", "opencv-python-headless"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    if shutil.which("apt-get") and not Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").is_file():
        subprocess.run(["apt-get", "update", "-qq"], check=True)
        subprocess.run(["apt-get", "install", "-y", "-qq", "fonts-dejavu-core", "fonts-liberation"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install-deps", "chromium"], check=True)
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)

    if WORK_SRC.exists():
        shutil.rmtree(WORK_SRC)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    shutil.copytree(manifests[0].parent / "vietpayable_src", WORK_SRC)
    os.environ["VIETPAYABLE_ROOT"] = str(WORK_SRC)
    sys.path.insert(0, str(WORK_SRC / "src"))

    from data_engine.acquisition import apply_acquisition
    from data_engine.html_renderer import HtmlInvoiceRenderer
    from data_engine.invoice_builder import build_invoice_corpus
    from data_engine.procurement import build_procurement_ledger
    from domain.config import load_yaml

    cfg = load_yaml("configs/data_generation.yaml")
    rcfg = cfg["rendering"]
    corpus = build_invoice_corpus(build_procurement_ledger())
    picks = []
    seen = set()
    for rec in corpus:
        key = (rec["channel"], rec["stratum"] == "multipage_invoices")
        if key not in seen and rec["split"] == "train":
            seen.add(key)
            picks.append(rec)
        if len(picks) >= 4:
            break
    # Also grab 2 extra layout families for visual comparison.
    for rec in corpus:
        if rec["layout_family"] in ("LF02", "LF09") and rec["channel"] == "digital" and rec["document_id"] not in {p["document_id"] for p in picks}:
            picks.append(rec)
            if len(picks) >= 6:
                break

    rng = random.Random(int(cfg["seed"]) + 9)
    summary = []
    with HtmlInvoiceRenderer() as renderer:
        for rec in picks:
            pdf_bytes, pages, anns = renderer.render(rec, int(rcfg["digital_dpi"]), str(rcfg["synthetic_watermark"]))
            prefix = f"{rec['channel']}_{rec['layout_family']}_{rec['stratum']}"
            (OUT_DIR / f"{prefix}.pdf").write_bytes(pdf_bytes)
            for pi, pb in enumerate(pages, start=1):
                p_anns = [a for a in anns if a["page"] == pi]
                deg_bytes, deg_anns, tmeta = apply_acquisition(pb, rec["channel"], p_anns, rcfg, rng)
                (OUT_DIR / f"{prefix}_p{pi}.png").write_bytes(deg_bytes)
            summary.append({"doc": rec["document_id"], "prefix": prefix, "pages": len(pages), "lines": len(rec["line_items"]), "anns": len(anns), "channel": rec["channel"], "family": rec["layout_family"]})
    out = OUT_DIR / "preview_summary.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "manifest.sha256").write_text(f"{hashlib.sha256(out.read_bytes()).hexdigest()}  {out.name}\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
