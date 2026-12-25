"""Build strictly unclipped page/band SFT examples from existing train annotations.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from document_ai.page_pipeline import SEGMENT_PROMPT, crop_vertical_bands

_HEADER_MAP = (
    ("invoice_number", lambda c: c["invoice_number"]),
    ("invoice_series", lambda c: c["invoice_series"]),
    ("invoice_date", lambda c: c["invoice_date"]),
    ("po_reference", lambda c: c.get("po_reference")),
    ("seller_tax_id", lambda c: c["seller"]["tax_id"]),
    ("seller_name", lambda c: c["seller"]["name"]),
    ("buyer_tax_id", lambda c: c["buyer"]["tax_id"]),
)
_TOTAL_MAP = (
    ("subtotal_amount", lambda c: c["subtotal_amount"]),
    ("total_tax_amount", lambda c: c["total_tax_amount"]),
    ("total_amount", lambda c: c["total_amount"]),
)


def _inside_band(ann: dict[str, Any], page_idx: int, y0: int, y1: int, margin: float = 2.0) -> bool:
    if int(ann.get("page", 0)) != page_idx:
        return False
    poly = ann.get("polygon") or []
    if len(poly) != 4:
        return False
    ys = [float(p[1]) for p in poly]
    return min(ys) >= (y0 + margin) and max(ys) <= (y1 - margin)


def build_band_sft_examples(
    doc_dir: Path,
    pages: list[str],
    canonical: dict[str, Any],
    bands_for_page_1: int = 2,
    overlap_ratio: float = 0.08,
) -> list[tuple[Image.Image, str, str]]:
    """Slice a multi-page train document into strictly unclipped (image, prompt, json) samples."""
    ann_path = doc_dir / "annotations.json"
    if not ann_path.is_file():
        return []
    anns = list(json.loads(ann_path.read_text(encoding="utf-8")).get("fields", []))
    by_field: dict[str, list[dict[str, Any]]] = {}
    for a in anns:
        by_field.setdefault(str(a.get("field", "")), []).append(a)

    examples: list[tuple[Image.Image, str, str]] = []
    for p_idx, pg_name in enumerate(pages, start=1):
        img = Image.open(doc_dir / pg_name).convert("RGB")
        n_bands = bands_for_page_1 if (p_idx == 1 and len(pages) > 1) else 1
        bands = crop_vertical_bands(img, num_bands=n_bands, overlap_ratio=overlap_ratio) if n_bands > 1 else [((0, 0, img.size[0], img.size[1]), img)]
        for (_, y0, _, y1), crop in bands:
            target: dict[str, Any] = {}
            for key, getter in (*_HEADER_MAP, *_TOTAL_MAP):
                hits = by_field.get(key, [])
                target[key] = getter(canonical) if any(_inside_band(h, p_idx, y0, y1) for h in hits) else None
            vis_lines: list[dict[str, Any]] = []
            for ln in canonical["line_items"]:
                rid = str(ln["row_id"])
                row_anns = [a for k in (f"line.{rid}.row_id", f"line.{rid}.sku", f"line.{rid}.line_amount") for a in by_field.get(k, [])]
                if not row_anns:
                    continue
                if all(_inside_band(a, p_idx, y0, y1) for a in row_anns):
                    vis_lines.append({
                        "row_id": ln["row_id"],
                        "sku": ln["sku"],
                        "description": ln["description"],
                        "uom": ln["uom"],
                        "quantity": ln["quantity"],
                        "unit_price": ln["unit_price"],
                        "line_amount": ln["line_amount"],
                        "vat_rate": ln["vat_rate"],
                    })
            if not vis_lines and target["total_amount"] is None and target["invoice_number"] is None:
                continue
            target["line_items"] = vis_lines
            examples.append((crop, SEGMENT_PROMPT, json.dumps(target, ensure_ascii=False)))
    return examples
