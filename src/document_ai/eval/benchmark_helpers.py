"""Shared helpers for Kaggle G2 benchmark and G3 fine-tuning jobs."""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path
from typing import Any


def locate_source_and_dataset(work_src: Path, work_data: Path) -> tuple[Path, Path]:
    """Copy unpacked source bundle and extract/locate synthetic dataset under /tmp."""
    if work_src.exists():
        shutil.rmtree(work_src)
    manifests = sorted(Path("/kaggle/input").rglob("source_manifest.json"))
    if not manifests:
        raise FileNotFoundError("Missing source_manifest.json in /kaggle/input")
    shutil.copytree(manifests[0].parent / "vietpayable_src", work_src)
    os.environ["VIETPAYABLE_ROOT"] = str(work_src)

    if work_data.exists():
        shutil.rmtree(work_data)
    zips = sorted(Path("/kaggle/input").rglob("synthetic_vat_dataset.zip"))
    if zips:
        work_data.mkdir(parents=True)
        with zipfile.ZipFile(zips[0], "r") as zf:
            zf.extractall(work_data)
        return work_src, work_data
    data_manifests = sorted(Path("/kaggle/input").rglob("manifest.jsonl"))
    if not data_manifests:
        raise FileNotFoundError("Missing synthetic dataset in /kaggle/input")
    return work_src, data_manifests[0].parent


def load_split_rows(data_root: Path, split: str, subset: str | None = None) -> list[dict[str, Any]]:
    """Read manifest.jsonl entries matching the requested split and optional dev subset."""
    rows: list[dict[str, Any]] = []
    for line in (data_root / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item.get("split") != split:
            continue
        if subset and item.get("dev_subset") != subset:
            continue
        rows.append(item)
    return rows


def select_stratified_dev_cohort(data_root: Path, limit: int = 40) -> list[dict[str, Any]]:
    """Deterministically select a round-robin stratified cohort from dev_selection."""
    pool = load_split_rows(data_root, "dev", subset="selection")
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in sorted(pool, key=lambda r: str(r["document_id"])):
        key = (str(row.get("stratum", "")), str(row.get("channel", "")))
        buckets.setdefault(key, []).append(row)
    selected: list[dict[str, Any]] = []
    keys = sorted(buckets.keys())
    idx = 0
    while len(selected) < limit and keys:
        progressed = False
        for k in keys:
            if idx < len(buckets[k]):
                selected.append(buckets[k][idx])
                progressed = True
                if len(selected) >= limit:
                    break
        if not progressed:
            break
        idx += 1
    return selected


def gold_view_from_canonical(canonical: dict[str, Any]) -> dict[str, Any]:
    """Project full canonical invoice record into evaluation gold schema (all 13 header fields + all line cols)."""
    return {
        "invoice_form": canonical.get("invoice_form"),
        "invoice_series": canonical.get("invoice_series"),
        "invoice_number": canonical["invoice_number"],
        "invoice_date": canonical["invoice_date"],
        "currency": canonical.get("currency", "VND"),
        "po_reference": canonical.get("po_reference"),
        "seller_name": canonical["seller"]["name"],
        "seller_tax_id": canonical["seller"]["tax_id"],
        "buyer_name": canonical["buyer"]["name"],
        "buyer_tax_id": canonical["buyer"]["tax_id"],
        "subtotal_amount": canonical["subtotal_amount"],
        "total_tax_amount": canonical["total_tax_amount"],
        "total_amount": canonical["total_amount"],
        "line_items": canonical["line_items"],
    }


def gold_json_target(canonical: dict[str, Any]) -> str:
    """Serialize canonical record as exact SFT JSON target string."""
    target = {
        "invoice_number": canonical["invoice_number"],
        "invoice_series": canonical["invoice_series"],
        "invoice_date": canonical["invoice_date"],
        "po_reference": canonical.get("po_reference"),
        "seller_tax_id": canonical["seller"]["tax_id"],
        "seller_name": canonical["seller"]["name"],
        "buyer_tax_id": canonical["buyer"]["tax_id"],
        "subtotal_amount": canonical["subtotal_amount"],
        "total_tax_amount": canonical["total_tax_amount"],
        "total_amount": canonical["total_amount"],
        "line_items": [
            {
                "row_id": ln["row_id"],
                "sku": ln["sku"],
                "description": ln["description"],
                "uom": ln["uom"],
                "quantity": ln["quantity"],
                "unit_price": ln["unit_price"],
                "line_amount": ln["line_amount"],
                "vat_rate": ln["vat_rate"],
            }
            for ln in canonical["line_items"]
        ],
    }
    return json.dumps(target, ensure_ascii=False)
